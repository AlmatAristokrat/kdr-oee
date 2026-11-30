"""Интеграция с брокером: событие проходит через шину и применяется воркером.

Локально RabbitMQ нет — тест сам снимается с учёта, если брокер недоступен. В CI он поднимается
сервисом rabbitmq, и это единственное место, где шина проверяется по-настоящему
(та же логика, что с PostgreSQL: docs/adr/0004).
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app import bus
from app import worker as bus_worker
from tests.test_events import S01_DIR, state_event


def _broker_available() -> bool:
    async def probe() -> bool:
        try:
            connection = await asyncio.wait_for(bus.connect(), timeout=5)
        except Exception:
            return False
        await connection.close()
        return True

    return asyncio.run(probe())


pytestmark = [
    pytest.mark.bus,
    pytest.mark.skipif(not _broker_available(), reason="RabbitMQ недоступен (локально его нет)"),
]


async def _round_trip(payload: dict) -> None:
    connection = await bus.connect()
    async with connection:
        channel = await connection.channel()
        queue = await bus.declare_ingest_queue(channel)
        await queue.purge()  # чужие сообщения от предыдущих прогонов не мешают
        await bus.publish_event(payload)
        message = await asyncio.wait_for(queue.get(no_ack=False, fail=False), timeout=10)
        assert message is not None, "событие не дошло до очереди oee.ingest"
        await message.ack()
        await bus_worker.handle(message.body)


def test_event_reaches_database_through_the_bus(client: TestClient) -> None:
    client.post("/api/import", json={"path": str(S01_DIR)})
    client.post("/api/shifts/S01/reset")

    event = state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN")
    asyncio.run(_round_trip(event))

    intervals = client.get("/api/shifts/S01/timeline").json()["intervals"]
    assert [i["record_id"] for i in intervals] == ["S01-R0"]
    assert intervals[0]["state"] == "RUN"


def test_real_duplicate_through_the_bus_is_idempotent(client: TestClient) -> None:
    """Брокер доставляет «как минимум один раз»: вторая доставка не должна ломать смену."""
    client.post("/api/import", json={"path": str(S01_DIR)})
    client.post("/api/shifts/S01/reset")

    event = state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN")
    asyncio.run(_round_trip(event))
    asyncio.run(_round_trip(event))

    intervals = client.get("/api/shifts/S01/timeline").json()["intervals"]
    assert len(intervals) == 1
