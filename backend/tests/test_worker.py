"""Воркер шины без брокера: маршрутизация «изменились доказательства → oee.classify».

Брокер здесь не нужен: публикация подменена, проверяется само решение воркера — писать всегда,
классифицировать только по флагу `changed`, и не падать на ядовитом сообщении.
"""

import asyncio
import json
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError, IntegrityError, InterfaceError, OperationalError

from app import bus, models
from app import worker as bus_worker
from app.db import SessionLocal
from app.queries import NotFoundError
from tests.conftest import S01_DIR
from tests.test_events import state_event


class FakeMessage:
    """Сообщение брокера без соединения: запоминает, подтвердили его или отправили в DLQ."""

    def __init__(self, body: bytes) -> None:
        self.body = body
        self.acked = False
        self.nacked: bool | None = None

    async def ack(self) -> None:
        self.acked = True

    async def nack(self, requeue: bool) -> None:
        self.nacked = requeue


class FakeQueueIterator:
    def __init__(self, messages: list[FakeMessage]) -> None:
        self._messages = list(messages)

    async def __aenter__(self) -> "FakeQueueIterator":
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    def __aiter__(self) -> "FakeQueueIterator":
        return self

    async def __anext__(self) -> FakeMessage:
        if not self._messages:
            raise StopAsyncIteration
        return self._messages.pop(0)


class FakeQueue:
    def __init__(self, messages: list[FakeMessage], name: str = "oee.ingest") -> None:
        self._messages = messages
        self.name = name

    def iterator(self) -> FakeQueueIterator:
        return FakeQueueIterator(self._messages)


def _db_down() -> OperationalError:
    """Та же ошибка, что видит воркер, пока PostgreSQL перезапускается."""
    return OperationalError("SELECT 1", {}, ConnectionError("connection refused"))


def _interface_down() -> InterfaceError:
    return InterfaceError("SELECT 1", {}, ConnectionError("connection reset"))


def _connection_invalidated() -> DBAPIError:
    return DBAPIError("SELECT 1", {}, ConnectionError("server closed the connection"), connection_invalidated=True)


# Все три вида временной ошибки БД обрабатываются одинаково: повтор, а не DLQ
TRANSIENT_DB_ERRORS: list[Callable[[], Exception]] = [_db_down, _interface_down, _connection_invalidated]


def _record_sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Паузы повторения — без реального ожидания."""
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr(bus_worker.asyncio, "sleep", fake_sleep)
    return delays


def _drain(queue: FakeQueue, handler) -> None:
    asyncio.run(bus_worker._drain(queue, handler))


def _prepare(client: TestClient) -> None:
    """Загрузить смену S01 и очистить факты: события пойдут как с пустого места."""
    client.post("/api/import", json={"path": str(S01_DIR)})
    client.post("/api/shifts/S01/reset")


def _classification_count() -> int:
    with SessionLocal() as session:
        return session.scalar(select(func.count()).select_from(models.StopClassification)) or 0


def _record_publishes(monkeypatch: pytest.MonkeyPatch) -> dict[str, list[dict[str, Any]]]:
    """Подменить публикацию: запомнить, что воркер отправил в поток и в очередь классификации."""
    sent: dict[str, list[dict[str, Any]]] = {"stream": [], "classify": []}

    async def fake_stream(payload: dict[str, Any]) -> None:
        sent["stream"].append(payload)

    async def fake_classify(payload: dict[str, Any]) -> None:
        sent["classify"].append(payload)

    monkeypatch.setattr(bus, "publish_stream", fake_stream)
    monkeypatch.setattr(bus, "publish_classify", fake_classify)
    return sent


def _handle(payload: dict[str, Any]) -> None:
    asyncio.run(bus_worker.handle(json.dumps(payload).encode()))


def test_changed_event_is_published_to_classify(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Сообщение контроллера меняет доказательства — воркер ставит задание ИИ."""
    _prepare(client)
    sent = _record_publishes(monkeypatch)
    payload = {
        "machine_id": "TPA-01",
        "shift_id": "S01",
        "type": "message",
        "time": "2026-11-01T09:41:00+05:00",
        "payload": {"record_id": "S01-A0", "message": "Подача гранулята прервана"},
    }

    _handle(payload)

    assert [(m["type"], m["shift_id"]) for m in sent["classify"]] == [("message", "S01")]
    assert len(sent["stream"]) == 1  # снимок разослан независимо от флага


def test_unchanged_event_is_not_published_to_classify(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Цикл доказательств не меняет: задание ИИ не создаётся — 3–4 с модели не тратятся."""
    _prepare(client)
    sent = _record_publishes(monkeypatch)
    payload = {
        "machine_id": "TPA-01",
        "shift_id": "S01",
        "type": "cycle",
        "time": "2026-11-01T08:00:30+05:00",
        "payload": {"cycle_no": 1, "duration_s": 30, "produced": 2},
    }

    _handle(payload)

    assert sent["classify"] == []
    assert len(sent["stream"]) == 1


def test_ingest_path_does_not_classify(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Запись больше не зовёт модель: закрытие STOP только ставит задание, вердикта ещё нет."""
    _prepare(client)
    _record_publishes(monkeypatch)
    for event in (
        state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN"),
        state_event("2026-11-01T09:40:00+05:00", "S01-D0", "STOP"),
        state_event("2026-11-01T10:10:00+05:00", "S01-R1", "RUN"),  # закрывает STOP
    ):
        _handle(event)

    assert _classification_count() == 0


def test_classify_handler_makes_the_verdict(client: TestClient) -> None:
    """Второй обработчик — тот, что читает oee.classify, — и есть место вызова модели."""
    _prepare(client)
    for event in (
        state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN"),
        state_event("2026-11-01T09:40:00+05:00", "S01-D0", "STOP"),
        state_event("2026-11-01T10:10:00+05:00", "S01-R1", "RUN"),
    ):
        bus_worker.apply_threadsafe(event)

    bus_worker.classify_threadsafe({"machine_id": "TPA-01", "shift_id": "S01"})

    with SessionLocal() as session:
        rows = session.scalars(select(models.StopClassification)).all()
    assert [r.stop_record_id for r in rows] == ["S01-D0"]
    assert rows[0].category


def test_poison_classify_message_raises_so_the_consumer_survives() -> None:
    """Ядовитое задание (неизвестная смена) — исключение: _drain уводит его в DLQ, цикл живёт дальше."""
    with pytest.raises(NotFoundError):
        bus_worker.classify_threadsafe({"machine_id": "TPA-01", "shift_id": "S99"})


@pytest.mark.parametrize("make_error", TRANSIENT_DB_ERRORS, ids=["operational", "interface", "invalidated"])
def test_transient_db_error_retries_then_acks(
    monkeypatch: pytest.MonkeyPatch, make_error: Callable[[], Exception]
) -> None:
    """База недоступна — то же сообщение повторяется с паузой 1, 2, 4… до потолка 30 с, затем ack."""
    message = FakeMessage(b"event")
    delays = _record_sleeps(monkeypatch)
    calls = 0

    async def handler(_body: bytes) -> None:
        nonlocal calls
        calls += 1
        if calls <= 6:
            raise make_error()

    _drain(FakeQueue([message]), handler)

    assert calls == 7
    assert delays == [1, 2, 4, 8, 16, 30]  # рост с удвоением и потолком
    assert message.acked is True
    assert message.nacked is None  # в DLQ не отправляли


def test_retry_keeps_message_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """Второе сообщение не обгоняет первое, пока первое ждёт базу."""
    first, second = FakeMessage(b"first"), FakeMessage(b"second")
    delays = _record_sleeps(monkeypatch)
    seen: list[str] = []

    async def handler(body: bytes) -> None:
        text = body.decode()
        seen.append(text)
        if text == "first" and seen.count("first") == 1:
            raise _db_down()

    _drain(FakeQueue([first, second]), handler)

    assert seen == ["first", "first", "second"]
    assert delays == [1]
    assert first.acked is True and second.acked is True
    assert first.nacked is None and second.nacked is None


@pytest.mark.parametrize(
    "make_error",
    [lambda: ValueError("плохой payload"), lambda: IntegrityError("INSERT", {}, Exception("constraint"))],
    ids=["payload", "integrity"],
)
def test_permanent_error_goes_to_dlq_without_retries(
    monkeypatch: pytest.MonkeyPatch, make_error: Callable[[], Exception]
) -> None:
    """Плохой payload или IntegrityError — постоянная ошибка: одна попытка и DLQ, без повторов."""
    message = FakeMessage(b"not json")
    delays = _record_sleeps(monkeypatch)
    calls = 0

    async def handler(_body: bytes) -> None:
        nonlocal calls
        calls += 1
        raise make_error()

    _drain(FakeQueue([message]), handler)

    assert calls == 1
    assert delays == []
    assert message.acked is False
    assert message.nacked is False


def test_cancel_during_pause_leaves_message_unconfirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Остановка воркера во время паузы не подтверждает и не отбрасывает сообщение."""
    message = FakeMessage(b"event")

    async def handler(_body: bytes) -> None:
        raise _db_down()

    async def cancelled_sleep(_delay: float) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(bus_worker.asyncio, "sleep", cancelled_sleep)

    with pytest.raises(asyncio.CancelledError):
        _drain(FakeQueue([message]), handler)

    assert message.acked is False
    assert message.nacked is None


def test_retry_after_partial_write_is_idempotent(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ошибка после записи события: повтор того же сообщения не создаёт дубль и завершается ack."""
    _prepare(client)
    delays = _record_sleeps(monkeypatch)
    published = 0

    async def flaky_stream(_payload: dict[str, Any]) -> None:
        nonlocal published
        published += 1
        if published == 1:
            raise _db_down()

    async def fake_classify(_payload: dict[str, Any]) -> None:
        return None

    monkeypatch.setattr(bus, "publish_stream", flaky_stream)
    monkeypatch.setattr(bus, "publish_classify", fake_classify)

    event = state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN")
    message = FakeMessage(json.dumps(event).encode())
    _drain(FakeQueue([message]), bus_worker.handle)

    assert message.acked is True
    assert message.nacked is None
    assert delays == [1]
    assert published == 2  # запись прошла в первой попытке, повтор её не дублировал
    with SessionLocal() as session:
        rows = session.scalars(select(models.StateInterval).where(models.StateInterval.record_id == "S01-R0")).all()
    assert len(rows) == 1
