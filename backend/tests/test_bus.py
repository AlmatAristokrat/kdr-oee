"""Интеграция с брокером: событие проходит через шину и применяется воркером.

Локально RabbitMQ нет — тест сам снимается с учёта, если брокер недоступен. В CI он поднимается
сервисом rabbitmq, и это единственное место, где шина проверяется по-настоящему
(та же логика, что с PostgreSQL: docs/adr/0004).

Здесь же проверяется разделение путей: очередь записи (`oee.ingest`) только пишет и, если событие
изменило доказательства для вердикта, ставит задание в очередь классификации (`oee.classify`).

Имена обменов и очередей получают тестовый префикс, а очереди перед каждым обменом очищаются:
прогон не читает и не стирает сообщения рабочего стенда. RABBITMQ_URL берётся из окружения как есть.
"""

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import bus, models
from app import worker as bus_worker
from app.db import SessionLocal
from tests.conftest import S01_DIR
from tests.test_events import state_event


def _broker_available() -> bool:
    async def probe() -> bool:
        try:
            connection = await asyncio.wait_for(bus.connect(), timeout=5)
        except Exception:
            return False
        await connection.close()
        return True

    return asyncio.run(probe())


# Отдельный префикс: те же имена, что у рабочего стенда, ломали бы его очереди и сообщения
TEST_PREFIX = "oee.test."
BUS_NAMES = (
    "EXCHANGE_EVENTS",
    "EXCHANGE_STREAM",
    "QUEUE_INGEST",
    "EXCHANGE_DLX",
    "QUEUE_DLQ",
    "EXCHANGE_CLASSIFY",
    "QUEUE_CLASSIFY",
    "EXCHANGE_CLASSIFY_DLX",
    "QUEUE_CLASSIFY_DLQ",
)

pytestmark = [
    pytest.mark.bus,
    pytest.mark.skipif(not _broker_available(), reason="RabbitMQ недоступен (локально его нет)"),
]


@pytest.fixture(autouse=True)
def isolated_bus_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """Все обмены и очереди теста — под своим префиксом, рабочие имена не затрагиваются."""
    for name in BUS_NAMES:
        monkeypatch.setattr(bus, name, TEST_PREFIX + getattr(bus, name))


def _prepare(client: TestClient) -> None:
    client.post("/api/import", json={"path": str(S01_DIR)})
    client.post("/api/shifts/S01/reset")


async def _round_trip(payload: dict) -> None:
    connection = await bus.connect()
    async with connection:
        channel = await connection.channel()
        queue = await bus.declare_ingest_queue(channel)
        await queue.purge()  # чужие сообщения от предыдущих прогонов не мешают
        await (await bus.declare_classify_queue(channel)).purge()
        await bus.publish_event(payload)
        message = await asyncio.wait_for(queue.get(no_ack=False, fail=False), timeout=10)
        assert message is not None, "событие не дошло до очереди oee.ingest"
        await message.ack()
        await bus_worker.handle(message.body)


async def _routed_to_classify(payload: dict) -> list[dict]:
    """Прогнать событие через очередь записи и воркер; вернуть задания, ушедшие в oee.classify."""
    connection = await bus.connect()
    async with connection:
        channel = await connection.channel()
        ingest = await bus.declare_ingest_queue(channel)
        classify = await bus.declare_classify_queue(channel)
        await ingest.purge()
        await classify.purge()
        await bus.publish_event(payload)
        message = await asyncio.wait_for(ingest.get(no_ack=False, fail=False), timeout=10)
        assert message is not None, "событие не дошло до очереди oee.ingest"
        await message.ack()
        await bus_worker.handle(message.body)
        routed: list[dict] = []
        while (queued := await classify.get(no_ack=False, fail=False)) is not None:
            routed.append(json.loads(queued.body))
            await queued.ack()
        return routed


def _classification_count() -> int:
    with SessionLocal() as session:
        return session.scalar(select(func.count()).select_from(models.StopClassification)) or 0


def test_event_reaches_database_through_the_bus(client: TestClient) -> None:
    _prepare(client)

    event = state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN")
    asyncio.run(_round_trip(event))

    intervals = client.get("/api/shifts/S01/timeline").json()["intervals"]
    assert [i["record_id"] for i in intervals] == ["S01-R0"]
    assert intervals[0]["state"] == "RUN"


def test_real_duplicate_through_the_bus_is_idempotent(client: TestClient) -> None:
    """Брокер доставляет «как минимум один раз»: вторая доставка не должна ломать смену."""
    _prepare(client)

    event = state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN")
    asyncio.run(_round_trip(event))
    asyncio.run(_round_trip(event))

    intervals = client.get("/api/shifts/S01/timeline").json()["intervals"]
    assert len(intervals) == 1


def test_changed_event_goes_to_classify_queue(client: TestClient) -> None:
    """Сообщение контроллера меняет доказательства для вердикта — ставится задание в oee.classify."""
    _prepare(client)
    payload = {
        "machine_id": "TPA-01",
        "shift_id": "S01",
        "type": "message",
        "time": "2026-11-01T09:41:00+05:00",
        "payload": {"record_id": "S01-A0", "message": "Нижний уровень в бункере"},
    }

    routed = asyncio.run(_routed_to_classify(payload))

    assert [(m["type"], m["shift_id"]) for m in routed] == [("message", "S01")]


def test_unchanged_event_skips_classification(client: TestClient) -> None:
    """Цикл доказательств не меняет: 3–4 с модели не тратятся — задания ИИ нет."""
    _prepare(client)
    payload = {
        "machine_id": "TPA-01",
        "shift_id": "S01",
        "type": "cycle",
        "time": "2026-11-01T08:00:30+05:00",
        "payload": {"cycle_no": 1, "duration_s": 30, "produced": 2},
    }

    assert asyncio.run(_routed_to_classify(payload)) == []


def test_classify_consumer_makes_the_verdict(client: TestClient) -> None:
    """Путь записи только пишет; вердикт появляется, когда задание разбирает второй консьюмер."""
    _prepare(client)
    for event in (
        state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN"),
        state_event("2026-11-01T09:40:00+05:00", "S01-D0", "STOP"),
        state_event("2026-11-01T10:10:00+05:00", "S01-R1", "RUN"),  # закрывает STOP
    ):
        asyncio.run(_routed_to_classify(event))
    assert _classification_count() == 0  # запись вердикт не считает

    bus_worker.classify_threadsafe({"machine_id": "TPA-01", "shift_id": "S01"})  # медленный консьюмер

    with SessionLocal() as session:
        rows = session.scalars(select(models.StopClassification)).all()
    assert [r.stop_record_id for r in rows] == ["S01-D0"]
    assert rows[0].category


def test_ingest_queue_is_single_active_consumer() -> None:
    """Порядок закрытия интервалов держит брокер: у очереди записи ровно один активный консьюмер."""

    async def declared_arguments() -> dict:
        connection = await bus.connect()
        async with connection:
            channel = await connection.channel()
            await bus.declare_ingest_queue(channel)
            queue = await channel.declare_queue(bus.QUEUE_INGEST, passive=True)
            return dict(queue.arguments or {})

    assert asyncio.run(declared_arguments()).get("x-single-active-consumer") is True
