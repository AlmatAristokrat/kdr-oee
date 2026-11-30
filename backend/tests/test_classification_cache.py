"""Кеш классификаций адресуется по содержимому (ADR 0003): устаревший вердикт не подменяет актуальный.

Сценарий дефекта: закрытие STOP и заметка мастера приходят одним временем, две фоновые
классификации идут параллельно, и расчёт по снимку без заметки завершается последним.
Читатель обязан брать строку с хешем текущего контекста, а писатель — не сохранять устаревший расчёт.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from typing import Any

from app import models
from app.ai.prompts import PROMPT_VERSION
from app.stop_service import classify_contexts, stop_context
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from tests.conftest import S01_DIR

TZ = timezone(timedelta(hours=5))
MACHINE = "TPA-01"
MESSAGE = "Подача гранулята прервана"
NOTE = "Биг-бэг привезли с соседнего участка, затем запустились."


def _event(client: TestClient, kind: str, time: str, payload: dict[str, Any]) -> None:
    resp = client.post(
        "/api/events",
        json={"type": kind, "machine_id": MACHINE, "shift_id": "S01", "time": time, "payload": payload},
    )
    assert resp.status_code == 200, resp.text


def _replay_stop_with_note(client: TestClient) -> None:
    """Прогон событий: STOP закрывается и заметка приходит одним временем 10:10."""
    client.post("/api/import", json={"path": str(S01_DIR)})
    assert client.post("/api/shifts/S01/reset").status_code == 200

    _event(client, "state", "2026-11-01T09:00:00+05:00", {"record_id": "S01-R0", "state": "RUN"})
    _event(client, "state", "2026-11-01T09:40:00+05:00", {"record_id": "S01-D0", "state": "STOP"})
    _event(
        client,
        "message",
        "2026-11-01T09:40:07+05:00",
        {"record_id": "S01-A0", "message": MESSAGE},
    )
    # Закрытие STOP: фоновая классификация считает по снимку без заметки
    _event(client, "state", "2026-11-01T10:10:00+05:00", {"record_id": "S01-R1", "state": "RUN"})
    # Заметка приходит тем же временем: второй расчёт видит её
    _event(
        client,
        "note",
        "2026-11-01T10:10:00+05:00",
        {
            "record_id": "S01-N0",
            "start": "2026-11-01T09:41:00+05:00",
            "end": "2026-11-01T10:10:00+05:00",
            "comment": NOTE,
        },
    )


def _count(session: Session, *, clarification: bool | None = None) -> int:
    stmt = select(func.count()).select_from(models.StopClassification)
    if clarification is not None:
        stmt = stmt.where(models.StopClassification.needs_clarification.is_(clarification))
    return session.scalar(stmt) or 0


def test_card_serves_verdict_with_arrived_note(client: TestClient, session: Session) -> None:
    """Заметка, пришедшая вместе с закрытием STOP, попадает в вердикт сразу."""
    _replay_stop_with_note(client)

    card = client.get("/api/stops/S01-D0").json()
    assert card["ai"]["needs_clarification"] is False
    assert "S01-N0" in card["ai"]["explanation"]
    assert card["ai"]["category"] == "ожидание сырья"

    stop = client.get("/api/shifts/S01/stops").json()[0]
    assert (stop["ai_category"], stop["needs_clarification"]) == ("ожидание сырья", False)
    summary = client.get("/api/shifts/S01/summary").json()
    assert summary["minutes_by_reason"]["ожидание сырья"] == 30
    assert summary["unclassified_min"] == 0


def test_stale_verdict_does_not_win_race(client: TestClient, session: Session) -> None:
    """Поздняя запись расчёта по снимку без заметки не подменяет вердикт с заметкой."""
    _replay_stop_with_note(client)
    assert _count(session, clarification=True) == 1  # устаревшая строка уже есть в базе

    # Гонка: поток, считавший по снимку без заметки, записывает результат последним
    stop = session.get(models.StateInterval, "S01-D0")
    current = stop_context(session, stop)
    assert current.note is not None
    stale = replace(current, note=None)  # снимок, который мог увидеть параллельный расчёт
    stale_row = models.StopClassification(
        stop_record_id=stale.record_id,
        category="ожидание сырья",
        confidence=0.6,
        explanation="Станок сообщил «Подача гранулята прервана» (S01-A0), заметки мастера нет: причина не ясна.",
        evidence_ids=["S01-A0"],
        needs_clarification=True,
        clarification_question="Заметки мастера по остановке S01-D0 нет. Подтвердите причину: «ожидание сырья»?",
        source="rules",
        model=None,
        input_hash=stale.input_hash(PROMPT_VERSION),
        created_at=datetime.now(UTC) + timedelta(minutes=1),  # заведомо позже актуальной строки
    )
    session.add(stale_row)
    session.commit()
    assert _count(session) == 3

    card = client.get("/api/stops/S01-D0").json()
    assert card["ai"]["needs_clarification"] is False
    assert "S01-N0" in card["ai"]["explanation"]
    assert "заметки мастера нет" not in card["ai"]["explanation"]

    stop_item = client.get("/api/shifts/S01/stops").json()[0]
    assert stop_item["needs_clarification"] is False
    summary = client.get("/api/shifts/S01/summary").json()
    assert summary["minutes_by_reason"]["ожидание сырья"] == 30 and summary["unclassified_min"] == 0


def test_stale_computation_is_not_persisted(client: TestClient, session: Session) -> None:
    """Вычисление по устаревшему снимку не сохраняется как самая свежая строка."""
    _replay_stop_with_note(client)
    before = _count(session)

    stop = session.get(models.StateInterval, "S01-D0")
    current = stop_context(session, stop)
    assert current.note is not None
    stale = replace(current, note=None)
    assert stale.input_hash(PROMPT_VERSION) != current.input_hash(PROMPT_VERSION)

    stats = classify_contexts(session, [stale], force=True)
    assert stats.classified == 0
    assert _count(session) == before

    card = client.get("/api/stops/S01-D0").json()
    assert card["ai"]["needs_clarification"] is False
    assert "S01-N0" in card["ai"]["explanation"]


def test_cached_verdict_avoids_new_row(client: TestClient, session: Session) -> None:
    """Кеш по хешу: без изменений данных модель заново не вызывается и строка не пишется."""
    _replay_stop_with_note(client)
    before = _count(session)

    stop = session.get(models.StateInterval, "S01-D0")
    stats = classify_contexts(session, [stop_context(session, stop)])
    assert (stats.classified, stats.cached) == (0, 1)
    assert _count(session) == before
