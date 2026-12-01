"""Контрольные значения S01 из кейса — обязаны совпасть (допуск ±0,01 п.п.)."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import models
from app.matching import match_stops
from app.oee import ShiftInput, StateSpan, compute_oee, minutes_by_reason
from tests.conftest import S01_DIR

TZ = timezone(timedelta(hours=5))
PP = 0.0001  # 0,01 процентного пункта в долях


def t(hm: str, s: int = 0) -> datetime:
    h, m = map(int, hm.split(":"))
    return datetime(2026, 11, 1, h, m, s, tzinfo=TZ)


S01_STATES = [
    StateSpan("S01-R0", "RUN", t("08:00"), t("09:40")),
    StateSpan("S01-D0", "STOP", t("09:40"), t("10:10")),
    StateSpan("S01-R1", "RUN", t("10:10"), t("11:50")),
    StateSpan("S01-B", "BREAK", t("11:50"), t("12:20")),
    StateSpan("S01-R2", "RUN", t("12:20"), t("14:00")),
    StateSpan("S01-D2", "STOP", t("14:00"), t("14:20")),
    StateSpan("S01-R3", "RUN", t("14:20"), t("16:00")),
]
S01 = ShiftInput(
    start=t("08:00"),
    end=t("16:00"),
    planned_seconds=27000,
    ideal_cycle_s=30,
    active_cavities=2,
    target_good=1500,
    states=S01_STATES,
    break_seconds=1800,
    produced=1440,
    rejected=72,
    quality_scope="whole_shift",
    cycles_produced=1440,
)


@dataclass
class Msg:
    record_id: str
    time: datetime


@dataclass
class Note:
    record_id: str
    start: datetime
    end: datetime
    created_at: datetime | None = None


# --- Расчёт -------------------------------------------------------------------------------------


def test_s01_time_components() -> None:
    r = compute_oee(S01)
    assert r.shift_duration_s / 60 == 480
    assert r.break_s / 60 == 30
    assert r.planned_s / 60 == 450
    assert r.downtime_s / 60 == 50
    assert r.run_s / 60 == 400
    assert r.run_s == 24000


def test_s01_oee_components() -> None:
    r = compute_oee(S01)
    assert r.availability == pytest.approx(0.8889, abs=PP)
    assert r.performance == pytest.approx(0.90, abs=PP)
    assert r.quality == pytest.approx(0.95, abs=PP)
    assert r.oee == pytest.approx(0.76, abs=PP)


def test_s01_inputs_and_output() -> None:
    r = compute_oee(S01)
    assert r.ideal_time_per_piece_s == 15
    assert r.ideal_time_s == 21600
    assert (r.target_good, r.good, r.produced, r.rejected) == (1500, 1368, 1440, 72)
    assert r.shortfall == 132
    assert r.theoretical_max == 1800
    assert r.data_complete is True
    assert r.coverage == 1.0
    assert r.cycles_match_quality is True


def test_no_signal_is_excluded_from_planned_time() -> None:
    """S10-подобная смена: 100 мин без связи не считаются ни работой, ни остановкой."""
    states = [*S01_STATES[:4], StateSpan("G", "NO_SIGNAL", t("12:20"), t("14:00")), *S01_STATES[5:]]
    r = compute_oee(ShiftInput(**{**S01.__dict__, "states": states, "produced": 1040, "rejected": 40}))
    assert r.no_signal_s / 60 == 100
    assert r.observed_planned_s / 60 == 350
    assert r.run_s / 60 == 300
    assert r.coverage == pytest.approx(350 / 450)
    assert r.data_complete is False
    assert r.performance == pytest.approx(1040 * 15 / 18000)


def test_missing_quality_gives_none_not_crash() -> None:
    r = compute_oee(ShiftInput(**{**S01.__dict__, "produced": None, "rejected": None}))
    assert r.availability == pytest.approx(400 / 450)
    assert r.performance is None and r.quality is None and r.oee is None and r.shortfall is None


# --- Сопоставление ------------------------------------------------------------------------------


def test_matching_s01() -> None:
    stops = [s for s in S01_STATES if s.state == "STOP"]
    messages = [Msg("S01-A0", t("09:40", 7)), Msg("S01-A2", t("14:00", 7))]
    notes = [Note("S01-N0", t("09:41"), t("10:10")), Note("S01-N2", t("14:01"), t("14:20"))]
    ev = match_stops(stops, messages, notes)

    assert ev["S01-D0"].message.record_id == "S01-A0"
    assert ev["S01-D0"].note.note.record_id == "S01-N0"
    assert ev["S01-D0"].note.overlap_s == 29 * 60
    assert ev["S01-D2"].message.record_id == "S01-A2"
    assert ev["S01-D2"].note.note.record_id == "S01-N2"


def test_matching_boundaries_and_largest_overlap() -> None:
    stop = StateSpan("D", "STOP", t("09:40"), t("10:10"))
    # Конец интервала исключён: сообщение ровно в 10:10 к остановке не относится
    messages = [Msg("A-start", t("09:40")), Msg("A-end", t("10:10"))]
    # Из двух заметок выбирается та, у которой пересечение больше
    notes = [Note("N-small", t("09:30"), t("09:45")), Note("N-big", t("09:50"), t("10:30"))]
    ev = match_stops([stop], messages, notes)["D"]
    assert [m.record_id for m in ev.messages] == ["A-start"]
    assert ev.note.note.record_id == "N-big"


def test_note_goes_to_stop_with_largest_overlap() -> None:
    d1 = StateSpan("D1", "STOP", t("09:00"), t("09:10"))
    d2 = StateSpan("D2", "STOP", t("09:12"), t("09:40"))
    ev = match_stops([d1, d2], [], [Note("N", t("09:05"), t("09:30"))])
    assert ev["D1"].note is None
    assert ev["D2"].note.note.record_id == "N"


def test_note_tie_break_uses_created_at() -> None:
    """При равном перекрытии главнее записанная позже — порядок на входе роли не играет."""
    stop = StateSpan("D", "STOP", t("09:40"), t("10:10"))
    early = Note("N-early", t("09:40"), t("10:10"), created_at=t("10:20"))
    late = Note("N-late", t("09:40"), t("10:10"), created_at=t("11:00"))
    assert match_stops([stop], [], [late, early])["D"].note.note.record_id == "N-late"
    assert match_stops([stop], [], [early, late])["D"].note.note.record_id == "N-late"

    # Равное время записи (импорт CSV) — запасное упорядочение по началу интервала:
    # у обеих заметок перекрытие 20 мин, но вторая начинается позже
    same_at = t("10:20")
    first = Note("N-start-early", t("09:40"), t("10:00"), created_at=same_at)
    second = Note("N-start-late", t("09:50"), t("10:10"), created_at=same_at)
    assert match_stops([stop], [], [second, first])["D"].note.note.record_id == "N-start-late"


# --- Решение мастера не меняет downtime и OEE ---------------------------------------------------


def test_category_change_moves_minutes_only() -> None:
    stops = [s for s in S01_STATES if s.state == "STOP"]
    before, _ = minutes_by_reason(stops, {"S01-D0": "поломка", "S01-D2": "ожидание сырья"})
    after, unclassified = minutes_by_reason(stops, {"S01-D0": "иное", "S01-D2": "ожидание сырья"})

    assert before == {"поломка": 30, "переналадка": 0, "ожидание сырья": 20, "иное": 0}
    assert after == {"поломка": 0, "переналадка": 0, "ожидание сырья": 20, "иное": 30}
    assert sum(after.values()) == sum(before.values()) == 50
    assert unclassified == 0
    # OEE от категорий не зависит вовсе: compute_oee их даже не принимает
    assert compute_oee(S01).oee == pytest.approx(0.76, abs=PP)


def test_category_change_via_db_keeps_summary(client: TestClient, session: Session) -> None:
    client.post("/api/import", json={"path": str(S01_DIR)})
    for stop_id, category in (("S01-D0", "поломка"), ("S01-D2", "ожидание сырья")):
        session.add(
            models.StopClassification(
                stop_record_id=stop_id,
                category=category,
                confidence=0.9,
                explanation="тест",
                evidence_ids=[],
                source="rules",
                input_hash="x",
            )
        )
    session.commit()
    before = client.get("/api/shifts/S01/summary").json()

    session.add(models.MasterDecision(stop_record_id="S01-D0", category="иное", author="мастер"))
    session.commit()
    after = client.get("/api/shifts/S01/summary").json()

    assert before["minutes_by_reason"]["поломка"] == 30
    assert after["minutes_by_reason"] == {"поломка": 0, "переналадка": 0, "ожидание сырья": 20, "иное": 30}
    assert after["downtime_min"] == before["downtime_min"] == 50
    assert after["oee"] == before["oee"]
    assert after["oee_pct"] == 76.0


# --- API экрана смены ---------------------------------------------------------------------------


def test_api_summary_s01(client: TestClient) -> None:
    client.post("/api/import", json={"path": str(S01_DIR)})
    s = client.get("/api/shifts/S01/summary").json()

    assert (s["target_good"], s["good"], s["produced"], s["rejected"]) == (1500, 1368, 1440, 72)
    assert (s["shortfall"], s["theoretical_max"]) == (132, 1800)
    assert s["lost_pieces_downtime"] == 200.0
    assert (s["planned_min"], s["downtime_min"], s["run_min"]) == (450, 50, 400)
    assert (s["availability_pct"], s["performance_pct"], s["quality_pct"], s["oee_pct"]) == (
        88.8889,
        90.0,
        95.0,
        76.0,
    )
    assert s["availability"] == pytest.approx(400 / 450)
    assert (s["coverage_pct"], s["no_signal_min"], s["data_complete"]) == (100.0, 0, True)
    assert s["inputs"]["ideal_time_s"] == {"value": 21600.0, "unit": "с", "label": "Идеальное время на весь выпуск"}
    assert s["start"] == "2026-11-01T08:00:00+05:00"
    assert "Доступность = 400 / 450 = 88,89 %" in s["calculation"]
    assert "OEE = 0,8889 × 0,9000 × 0,9500 = 76,00 %" in s["calculation"]


def test_api_timeline_list_and_errors(client: TestClient) -> None:
    client.post("/api/import", json={"path": str(S01_DIR)})
    timeline = client.get("/api/shifts/S01/timeline").json()
    assert [i["record_id"] for i in timeline["intervals"]] == [
        "S01-R0",
        "S01-D0",
        "S01-R1",
        "S01-B",
        "S01-R2",
        "S01-D2",
        "S01-R3",
    ]
    assert timeline["intervals"][1]["duration_min"] == 30
    assert timeline["messages"][0]["time"] == "2026-11-01T09:40:07+05:00"

    shifts = client.get("/api/shifts").json()
    assert [(x["shift_id"], x["oee_pct"]) for x in shifts] == [("S01", 76.0)]

    stops = client.get("/api/shifts/S01/stops").json()
    assert [(x["record_id"], x["duration_min"]) for x in stops] == [("S01-D0", 30), ("S01-D2", 20)]

    missing = client.get("/api/shifts/S99/summary")
    assert missing.status_code == 404 and "S99" in missing.json()["detail"]
