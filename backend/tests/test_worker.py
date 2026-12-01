"""Воркер шины без брокера: маршрутизация «изменились доказательства → oee.classify».

Брокер здесь не нужен: публикация подменена, проверяется само решение воркера — писать всегда,
классифицировать только по флагу `changed`, и не падать на ядовитом сообщении.
"""

import asyncio
import json
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import bus, models
from app import worker as bus_worker
from app.db import SessionLocal
from app.queries import NotFoundError
from tests.conftest import S01_DIR
from tests.test_events import state_event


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
