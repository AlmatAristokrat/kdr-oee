"""Живой режим: эмулятор воспроизводит S01, итог совпадает с исходными данными."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.config import get_settings
from app.db import engine, make_engine
from app.emulator import build_events, prepare, run
from tests.conftest import S01_DIR

STATE_BASE = {"machine_id": "TPA-01", "shift_id": "S01"}
D0_START = "2026-11-01T09:40:00+05:00"
D0_END = "2026-11-01T10:10:00+05:00"


def state_event(time: str, record_id: str, state: str) -> dict:
    """Событие смены состояния в формате эмулятора."""
    return {**STATE_BASE, "type": "state", "time": time, "payload": {"record_id": record_id, "state": state}}


def timeline(client: TestClient) -> list[tuple[str, str, str | None]]:
    """Интервалы состояний смены: (record_id, начало, конец)."""
    rows = client.get("/api/shifts/S01/timeline").json()["intervals"]
    return [(i["record_id"], i["start"], i["end"]) for i in rows]


def test_emulator_replays_s01(client: TestClient) -> None:
    prepare(client, S01_DIR)
    first_stop = None
    live = {}
    for event in build_events(S01_DIR):
        resp = client.post("/api/events", json=event)
        assert resp.status_code == 200, resp.text
        live = resp.json()["live"]
        if first_stop is None and live["current_state"] == "STOP":
            first_stop = live

    # Первая остановка — в 09:40, как в states.csv
    assert first_stop["current_record_id"] == "S01-D0"
    assert first_stop["current_state_since"] == "2026-11-01T09:40:00+05:00"
    assert first_stop["produced"] == 360  # 180 циклов × 2 гнезда до остановки (часть циклов 40 с вместо 30)
    # Итог выпуска совпадает со сводкой
    assert live["produced"] == 1440 and live["cycles_count"] == 720
    assert live["downtime_min"] == 50 and live["stops_count"] == 2

    summary = client.get("/api/shifts/S01/summary").json()
    assert summary["oee_pct"] == 76.0 and summary["downtime_min"] == 50
    # Остановки классифицированы в фоне после закрытия STOP и прихода заметки
    assert summary["minutes_by_reason"] == {"поломка": 30, "переналадка": 0, "ожидание сырья": 20, "иное": 0}

    timeline = client.get("/api/shifts/S01/timeline").json()["intervals"]
    assert [(i["record_id"], i["start"][11:16], i["end"][11:16]) for i in timeline] == [
        ("S01-R0", "08:00", "09:40"),
        ("S01-D0", "09:40", "10:10"),
        ("S01-R1", "10:10", "11:50"),
        ("S01-B", "11:50", "12:20"),
        ("S01-R2", "12:20", "14:00"),
        ("S01-D2", "14:00", "14:20"),
        ("S01-R3", "14:20", "16:00"),
    ]

    card = client.get("/api/stops/S01-D0").json()
    assert card["master_note"]["record_id"] == "S01-N0" and card["machine_message"]["record_id"] == "S01-A0"


def test_emulator_after_full_import_keeps_decisions(client: TestClient) -> None:
    """Прогон смены очищает факты, но решение мастера и его автор остаются и снова видны в карточке."""
    client.post("/api/import", json={"path": str(S01_DIR)})
    decided = client.post("/api/stops/S01-D0/decision", json={"category": "иное", "author": "Иванов"})
    assert decided.status_code == 200, decided.text

    live = run(client, S01_DIR, speed=0, verbose=False)  # TestClient — это httpx.Client
    assert live["produced"] == 1440
    stops = client.get("/api/shifts/S01/stops").json()
    assert [s["decided_by_master"] for s in stops] == [True, False]  # reset решения не тронул
    card = client.get("/api/stops/S01-D0").json()
    assert card["master_decision"]["author"] == "Иванов"
    assert card["final_category"] == "иное"  # решение мастера главнее вердикта ИИ
    assert len(card["decision_history"]) == 1  # прогон не задвоил историю


def test_websocket_streams_events(client: TestClient) -> None:
    prepare(client, S01_DIR)
    events = build_events(S01_DIR)
    with client.websocket_connect("/ws/shifts/S01") as ws:
        snapshot = ws.receive_json()
        assert snapshot["type"] == "snapshot" and snapshot["live"]["produced"] == 0

        assert events[0]["payload"]["state"] == "RUN" and events[1]["type"] == "cycle"
        client.post("/api/events", json=events[0])  # RUN в 08:00
        client.post("/api/events", json=events[1])  # первый цикл
        first, second = ws.receive_json(), ws.receive_json()
        assert first["type"] == "event" and first["event"]["payload"]["state"] == "RUN"
        assert first["live"]["current_state"] == "RUN"
        assert second["live"]["produced"] == 2


def test_event_errors(client: TestClient) -> None:
    prepare(client, S01_DIR)
    base = {"machine_id": "TPA-01", "shift_id": "S01", "time": "2026-11-01T08:00:00+05:00"}

    unknown = client.post("/api/events", json={**base, "shift_id": "S99", "type": "state", "payload": {"state": "RUN"}})
    assert unknown.status_code == 404

    bad = client.post("/api/events", json={**base, "type": "cycle", "payload": {"cycle_no": 0}})
    assert bad.status_code == 422 and "cycle_no" in bad.json()["detail"]

    naive = client.post(
        "/api/events", json={**base, "time": "2026-11-01T08:00:00", "type": "state", "payload": {"state": "RUN"}}
    )
    assert naive.status_code == 422

    client.post("/api/events", json={**base, "type": "state", "payload": {"record_id": "R", "state": "RUN"}})
    back = client.post(
        "/api/events",
        json={
            **base,
            "time": "2026-11-01T07:59:00+05:00",
            "type": "state",
            "payload": {"record_id": "D", "state": "STOP"},
        },
    )
    # Событие из прошлого — конфликт порядка, а не невалидный payload
    assert back.status_code == 409

    with client.websocket_connect("/ws/shifts/S01") as ws:
        assert ws.receive_json()["type"] == "snapshot"


def test_repeated_state_event_is_idempotent(client: TestClient) -> None:
    """Повтор события (at-least-once от шлюза) — 200, без дубля интервала и без изменения живых показателей."""
    prepare(client, S01_DIR)
    assert client.post("/api/events", json=state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN")).status_code == 200
    stop = state_event("2026-11-01T09:40:00+05:00", "S01-D0", "STOP")
    first_stop = client.post("/api/events", json=stop)
    assert first_stop.status_code == 200
    third = client.post("/api/events", json=state_event("2026-11-01T10:10:00+05:00", "S01-R1", "RUN"))
    assert third.status_code == 200
    before_timeline = timeline(client)
    assert [r[0] for r in before_timeline] == ["S01-R0", "S01-D0", "S01-R1"]
    with client.websocket_connect("/ws/shifts/S01") as ws:
        before_live = ws.receive_json()["live"]

    replay = client.post("/api/events", json=stop)  # шлюз повторил D0 после R1
    assert replay.status_code == 200, replay.text
    assert replay.json()["live"] == first_stop.json()["live"]  # тот же ответ на тот же повтор
    assert timeline(client) == before_timeline  # второго интервала D0 не появилось
    with client.websocket_connect("/ws/shifts/S01") as ws:
        assert ws.receive_json()["live"] == before_live  # changed=False — живые данные не сдвинулись


def test_out_of_order_state_conflicts(client: TestClient) -> None:
    """Новая запись старше открытого интервала — 409 с русским пояснением, данные не меняются."""
    prepare(client, S01_DIR)
    assert client.post("/api/events", json=state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN")).status_code == 200
    late = client.post("/api/events", json=state_event("2026-11-01T07:59:00+05:00", "S01-D9", "STOP"))
    assert late.status_code == 409, late.text
    assert "до последней смены состояния" in late.json()["detail"]
    assert [r[0] for r in timeline(client)] == ["S01-R0"]


def test_event_outside_shift_is_rejected(client: TestClient) -> None:
    """Сбитые часы контроллера: событие из чужой даты — 422 с объявленными рамками смены, смена не тронута."""
    prepare(client, S01_DIR)

    wrong_clock = client.post("/api/events", json=state_event("2027-01-01T00:00:00+05:00", "S01-X0", "RUN"))
    assert wrong_clock.status_code == 422, wrong_clock.text
    detail = wrong_clock.json()["detail"]
    assert "вне смены S01" in detail and "проверьте часы контроллера" in detail
    assert "2026-11-01T08:00:00+05:00" in detail and "2026-11-01T16:00:00+05:00" in detail
    assert timeline(client) == []  # ни одного интервала не появилось

    too_early = client.post("/api/events", json=state_event("2026-11-01T06:59:00+05:00", "S01-X1", "RUN"))
    assert too_early.status_code == 422 and "вне смены S01" in too_early.json()["detail"]
    assert timeline(client) == []


def test_event_within_tolerance_is_applied(client: TestClient) -> None:
    """Допуск из настроек: 30 минут до начала смены — всё ещё часы контроллера, событие принимается."""
    prepare(client, S01_DIR)

    slight = client.post("/api/events", json=state_event("2026-11-01T07:30:00+05:00", "S01-X0", "RUN"))
    assert slight.status_code == 200, slight.text
    assert [r[0] for r in timeline(client)] == ["S01-X0"]


# payload для каждого типа события: часы проверяются по event.time, а не по полям payload
OUT_OF_SHIFT_PAYLOADS = [
    ("state", {"record_id": "S01-X0", "state": "RUN"}),
    ("cycle", {"cycle_no": 1, "duration_s": 30.0, "produced": 2}),
    ("message", {"record_id": "S01-XM", "message": "тест"}),
    ("note", {"record_id": "S01-XN", "start": D0_START, "end": D0_END, "comment": "тест"}),
    ("quality", {"produced": 1440, "rejected": 72}),
]


def _event(kind: str, payload: dict, at: str) -> dict:
    return {"type": kind, "machine_id": "TPA-01", "shift_id": "S01", "time": at, "payload": payload}


@pytest.mark.parametrize(("kind", "payload"), OUT_OF_SHIFT_PAYLOADS)
def test_event_before_shift_is_rejected_for_all_types(client: TestClient, kind: str, payload: dict) -> None:
    """Сбитые часы контроллера: событие раньше смены — 422 для всех пяти типов."""
    prepare(client, S01_DIR)
    resp = client.post("/api/events", json=_event(kind, payload, "2026-10-31T23:00:00+05:00"))
    assert resp.status_code == 422, resp.text
    assert "вне смены S01" in resp.json()["detail"]


@pytest.mark.parametrize(("kind", "payload"), OUT_OF_SHIFT_PAYLOADS)
def test_event_after_shift_is_rejected_except_quality(client: TestClient, kind: str, payload: dict) -> None:
    """Позже смены — 422 для всех, кроме ОТК: сводка приходит после конца смены и принимается."""
    prepare(client, S01_DIR)
    resp = client.post("/api/events", json=_event(kind, payload, "2026-11-01T18:00:00+05:00"))
    if kind == "quality":
        assert resp.status_code == 200, resp.text
        assert client.get("/api/shifts/S01/summary").json()["produced"] == 1440
    else:
        assert resp.status_code == 422, resp.text
        assert "вне смены S01" in resp.json()["detail"]


def test_tolerance_comes_from_settings(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Допуск — настройка, а не константа: с нулём даже 30 минут до смены — уже 422."""
    prepare(client, S01_DIR)
    monkeypatch.setenv("EVENT_TIME_TOLERANCE_MIN", "0")
    get_settings.cache_clear()
    try:
        early = client.post("/api/events", json=state_event("2026-11-01T07:59:00+05:00", "S01-X0", "RUN"))
    finally:
        get_settings.cache_clear()

    assert early.status_code == 422 and "вне смены S01" in early.json()["detail"]
    # Ровно граница смены — уже в смене
    start = client.post("/api/events", json=state_event("2026-11-01T08:00:00+05:00", "S01-R0", "RUN"))
    assert start.status_code == 200, start.text


def test_sqlite_pragmas_for_concurrent_writers(tmp_path: Path) -> None:
    """SQLite в режиме WAL и с busy_timeout: живой поток событий не ловит database is locked."""
    fresh = make_engine(f"sqlite:///{tmp_path / 'wal.db'}")
    pragmas = [fresh]
    if engine.dialect.name == "sqlite":  # в CI второй режим — PostgreSQL, у него нет PRAGMA
        pragmas.insert(0, engine)
    for target in pragmas:
        with target.connect() as conn:
            assert conn.execute(text("PRAGMA journal_mode")).scalar() == "wal"
            assert conn.execute(text("PRAGMA busy_timeout")).scalar() == 5000
            assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
