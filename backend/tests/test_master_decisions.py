"""Решение мастера — человеческий факт, а не производная журнала: оно переживает прогон смены.

Проверяем через API три вещи:
- `POST /api/shifts/{id}/reset` чистит факты, но не решения мастера;
- после повторной отправки тех же событий карточка снова показывает решение с тем же автором
  (прогон пересоздаёт те же `record_id`, и привязка восстанавливается сама);
- из двух заметок, покрывающих остановку целиком, доказательством становится записанная позже.
"""

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.emulator import build_events
from tests.conftest import S01_DIR

AUTHOR = "Иванов"
DECISION = {"category": "иное", "comment": "Сбилась наладка, подтянули плиту", "author": AUTHOR}
NOTE_FIRST = "Ждали гранулу"
NOTE_SECOND = "Ждали гранулу, привезли позже обычного"


def _replay_states(client: TestClient) -> None:
    """Повторная отправка только событий состояния: остановки пересоздаются с теми же record_id."""
    events = [e for e in build_events(S01_DIR) if e["type"] == "state"]
    assert events, "в фикстуре S01 должны быть события состояний"
    for event in events:
        assert client.post("/api/events", json=event).status_code == 200


def test_decision_survives_reset(client: TestClient) -> None:
    """Сброс смены удаляет факты и кеш ИИ, но не решение мастера."""
    assert client.post("/api/import", json={"path": str(S01_DIR)}).status_code == 200
    decided = client.post("/api/stops/S01-D0/decision", json=DECISION)
    assert decided.status_code == 200, decided.text

    reset = client.post("/api/shifts/S01/reset")
    assert reset.status_code == 200, reset.text
    deleted = reset.json()["deleted"]
    # Решения не удаляются — и в ответе их нет
    assert "master_decisions" not in deleted
    assert deleted["states"] == 7 and deleted["cycles"] == 720
    # Интервалы ушли: карточка остановки пока недоступна
    assert client.get("/api/stops/S01-D0").status_code == 404

    # Прогон пересоздаёт те же record_id — решение привязывается к остановке снова
    _replay_states(client)
    card = client.get("/api/stops/S01-D0").json()
    assert card["master_decision"]["author"] == AUTHOR
    assert card["master_decision"]["category"] == "иное"
    assert card["final_category"] == "иное"


def test_decision_reattaches_after_full_replay(client: TestClient) -> None:
    """Полный прогон смены (reset + все события): карточка снова показывает решение и того же автора."""
    assert client.post("/api/import", json={"path": str(S01_DIR)}).status_code == 200
    assert client.post("/api/stops/S01-D0/decision", json=DECISION).status_code == 200

    assert client.post("/api/shifts/S01/reset").status_code == 200
    for event in build_events(S01_DIR):
        assert client.post("/api/events", json=event).status_code == 200

    card = client.get("/api/stops/S01-D0").json()
    assert card["master_decision"]["author"] == AUTHOR
    assert card["master_decision"]["comment"] == DECISION["comment"]
    assert len(card["decision_history"]) == 1
    stops = client.get("/api/shifts/S01/stops").json()
    assert [s["decided_by_master"] for s in stops] == [True, False]


def test_two_full_span_notes_later_one_wins(client: TestClient, session: Session) -> None:
    """Обе заметки покрывают остановку целиком — доказательством становится записанная позже."""
    assert client.post("/api/import", json={"path": str(S01_DIR)}).status_code == 200

    first = client.post("/api/stops/S01-D0/note", json={"text": NOTE_FIRST})
    assert first.status_code == 200, first.text
    assert first.json()["master_note"]["record_id"] == "S01-D0-MN0"

    second = client.post("/api/stops/S01-D0/note", json={"text": NOTE_SECOND, "author": AUTHOR})
    assert second.status_code == 200, second.text
    card = second.json()

    # Перекрытие у обеих одинаковое, время записи разное — выигрывает вторая
    assert card["master_note"]["record_id"] == "S01-D0-MN1"
    assert card["master_note"]["text"] == NOTE_SECOND
    assert card["master_note"]["overlap_min"] == 30
    # Новый текст ушёл и в доказательства для ИИ
    assert "S01-D0-MN1" in card["ai"]["evidence_ids"]
    assert "S01-D0-MN0" not in card["ai"]["evidence_ids"]
    # Обе заметки остались в журнале: он append-only
    ids = set(session.scalars(select(models.MasterNote.record_id)).all())
    assert {"S01-N0", "S01-N2", "S01-D0-MN0", "S01-D0-MN1"} <= ids
