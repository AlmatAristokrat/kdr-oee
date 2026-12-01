"""Заметка мастера с экрана переживает прогон смены.

Заметка с экрана — человеческий ввод, а не производная журнала телеметрии: `reset` удаляет
импортированные заметки и заметки из событий, но оставляет `source=screen`. После повторной
подачи событий карточка показывает ту же заметку, и ИИ ссылается на неё в `evidence_ids`.
При равном перекрытии заметка с экрана остаётся доводом, даже если импортированная/событийная
записана позже.
"""

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.emulator import build_events
from tests.conftest import S01_DIR, read_s01

NOTE = "Ждали гранулу, машина стояла без материала"
D0_START = "2026-11-01T09:40:00+05:00"
D0_END = "2026-11-01T10:10:00+05:00"


def _import(client: TestClient) -> None:
    resp = client.post("/api/import", json={"path": str(S01_DIR)})
    assert resp.status_code == 200, resp.text


def _screen_note(client: TestClient) -> dict:
    resp = client.post("/api/stops/S01-D0/note", json={"text": NOTE})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _note_source(session: Session, record_id: str) -> str:
    session.expire_all()
    note = session.get(models.MasterNote, record_id)
    assert note is not None
    return note.source


def _note_event(record_id: str, comment: str, at: str = D0_END) -> dict:
    return {
        "type": "note",
        "machine_id": "TPA-01",
        "shift_id": "S01",
        "time": at,
        "payload": {"record_id": record_id, "start": D0_START, "end": D0_END, "comment": comment},
    }


def test_screen_note_survives_reset_and_replay(client: TestClient, session: Session) -> None:
    """reset + повторная подача событий: карточка показывает ту же заметку, ИИ на неё ссылается."""
    _import(client)
    assert _note_source(session, "S01-N0") == "import"
    assert _screen_note(client)["master_note"]["record_id"] == "S01-D0-MN0"
    assert _note_source(session, "S01-D0-MN0") == "screen"

    reset = client.post("/api/shifts/S01/reset")
    assert reset.status_code == 200, reset.text
    # Импортированные заметки удалены, заметка с экрана осталась
    assert reset.json()["deleted"]["notes"] == 2
    assert _note_source(session, "S01-D0-MN0") == "screen"

    for event in build_events(S01_DIR):
        assert client.post("/api/events", json=event).status_code == 200

    card = client.get("/api/stops/S01-D0").json()
    assert card["master_note"]["record_id"] == "S01-D0-MN0"
    assert card["master_note"]["text"] == NOTE
    assert "S01-D0-MN0" in card["ai"]["evidence_ids"]
    # Пришедшие событиями заметки снова в журнале, но экранная — довод для ИИ
    assert _note_source(session, "S01-N0") == "event"
    ids = set(session.scalars(select(models.MasterNote.record_id)).all())
    assert {"S01-D0-MN0", "S01-N0", "S01-N2"} <= ids


def test_screen_note_wins_equal_overlap(client: TestClient) -> None:
    """Равное перекрытие: заметка с экрана главнее записанной позже событийной."""
    _import(client)
    _screen_note(client)

    # Та же остановка и то же перекрытие, но событие пришло позже — по прежнему правилу
    # выиграла бы эта заметка
    resp = client.post("/api/events", json=_note_event("S01-NX", "Заметка из события"))
    assert resp.status_code == 200, resp.text

    card = client.get("/api/stops/S01-D0").json()
    assert card["master_note"]["record_id"] == "S01-D0-MN0"
    assert card["master_note"]["overlap_min"] == 30
    assert "S01-D0-MN0" in card["ai"]["evidence_ids"]
    assert "S01-NX" not in card["ai"]["evidence_ids"]


def test_event_does_not_turn_screen_note_into_event(client: TestClient, session: Session) -> None:
    """Событие с record_id экранной заметки не превращает её в событийную и не стирает при reset."""
    _import(client)
    _screen_note(client)

    resp = client.post("/api/events", json=_note_event("S01-D0-MN0", "Заметка из события"))
    assert resp.status_code == 200, resp.text
    session.expire_all()
    note = session.get(models.MasterNote, "S01-D0-MN0")
    assert note is not None and note.source == "screen" and note.text == NOTE

    assert client.post("/api/shifts/S01/reset").status_code == 200
    assert _note_source(session, "S01-D0-MN0") == "screen"


def test_reimport_does_not_turn_screen_note_into_import(client: TestClient, session: Session) -> None:
    """Повторный импорт с record_id экранной заметки сохраняет source=screen."""
    _import(client)
    _screen_note(client)

    files = read_s01()
    files["notes.csv"] = files["notes.csv"].replace(b"S01-N0", b"S01-D0-MN0")
    resp = client.post("/api/import", files=[("files", ("notes.csv", files["notes.csv"], "text/csv"))])
    assert resp.status_code == 200, resp.text
    session.expire_all()
    note = session.get(models.MasterNote, "S01-D0-MN0")
    assert note is not None and note.source == "screen" and note.text == NOTE

    assert client.post("/api/shifts/S01/reset").status_code == 200
    assert (
        session.scalar(select(func.count()).select_from(models.MasterNote).where(models.MasterNote.source == "screen"))
        == 1
    )
