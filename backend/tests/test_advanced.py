"""Расширения: неполная смена (NO_SIGNAL), сравнение станков, замедленные циклы, автоимпорт, весь advanced."""

import pytest
from app.config import PROJECT_ROOT
from app.importer import import_path
from app.stop_service import classify_shift_keys
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import FIXTURES_DIR, S01_DIR

S10_DIR = FIXTURES_DIR / "S10"
ADVANCED_DIR = PROJECT_ROOT / "data" / "advanced"


def test_incomplete_shift_s10(client: TestClient) -> None:
    imported = client.post("/api/import", json={"path": str(S10_DIR)}).json()
    assert [w["code"] for w in imported["warnings"]] == ["incomplete_shift"]
    assert "покрытие данными 77.78 %" in imported["warnings"][0]["message"]

    s = client.get("/api/shifts/S10/summary").json()
    assert (s["data_complete"], s["no_signal_min"], s["coverage_pct"]) == (False, 100, 77.7778)
    assert s["quality_scope"] == "observed_cycles_only"
    assert s["planned_min"] == 450 and s["observed_planned_min"] == 350
    assert (s["downtime_min"], s["run_min"]) == (38, 312)
    assert s["availability"] == pytest.approx(312 / 350)
    assert s["performance"] == pytest.approx(2836 * 6 / 18720)  # 24 с / 4 гнезда = 6 с/шт
    assert s["oee_pct"] == 78.7714
    assert any("Нет связи 100 мин" in line for line in s["calculation"])

    timeline = client.get("/api/shifts/S10/timeline").json()
    assert "NO_SIGNAL" in [i["state"] for i in timeline["intervals"]]
    assert client.get("/api/shifts").json()[0]["data_complete"] is False


def test_machine_comparison(client: TestClient) -> None:
    client.post("/api/import", json={"path": str(S01_DIR)})
    client.post("/api/import", json={"path": str(S10_DIR)})
    machines = {m["machine_id"]: m for m in client.get("/api/analytics/machines").json()}

    assert set(machines) == {"TPA-01", "TPA-02"}
    tpa1 = machines["TPA-01"]
    assert (tpa1["shifts_count"], tpa1["avg_oee_pct"], tpa1["total_shortfall"]) == (1, 76.0, 132)
    assert tpa1["minutes_by_reason"]["поломка"] == 30
    assert machines["TPA-02"]["incomplete_shifts"] == ["S10"]


def test_slow_cycles_explain_performance_loss(client: TestClient) -> None:
    client.post("/api/import", json={"path": str(S01_DIR)})
    r = client.get("/api/shifts/S01/slow-cycles").json()

    assert (r["ideal_cycle_s"], r["threshold_s"], r["cycles_total"]) == (30, 36, 720)
    assert r["slow_cycles_count"] == 240
    assert r["lost_seconds"] == 2400 == r["performance_loss_s"]  # вся потеря производительности S01
    assert r["lost_pieces_equiv"] == 160
    assert [(p["start"][11:16], p["end"][11:16], p["cycles"]) for p in r["periods"]] == [
        ("08:43", "09:23", 60),
        ("10:52", "11:32", 60),
        ("12:59", "13:39", 60),
        ("14:59", "15:39", 60),
    ]

    strict = client.get("/api/shifts/S01/slow-cycles?ratio=1.5").json()
    assert strict["slow_cycles_count"] == 0
    assert client.get("/api/shifts/S01/slow-cycles?ratio=0.5").status_code == 422


def test_auto_import_on_empty_db(monkeypatch: pytest.MonkeyPatch, client: TestClient) -> None:
    import app.main as main

    monkeypatch.setattr(main.settings, "auto_import_path", str(S01_DIR))
    main._auto_import()
    main._auto_import()  # повторный вызов при непустой БД ничего не делает
    shifts = client.get("/api/shifts").json()
    assert [s["shift_id"] for s in shifts] == ["S01"]
    assert client.get("/api/shifts/S01/stops").json()[0]["ai_category"] == "поломка"


@pytest.mark.skipif(not ADVANCED_DIR.exists(), reason="data/advanced не распакован")
def test_full_advanced_dataset(client: TestClient, session: Session) -> None:
    # В тестах DATA_DIR указывает на фикстуры, поэтому импортируем напрямую, без ограничения пути API
    result = import_path(session, str(ADVANCED_DIR), restrict_to_data_dir=False)
    assert result.shifts == [f"S{n:02d}" for n in range(2, 11)]
    assert classify_shift_keys(session, result.shift_keys).classified == 18

    for shift in client.get("/api/shifts").json():
        s = client.get(f"/api/shifts/{shift['shift_id']}/summary").json()
        assert s["oee"] is not None and 0 < s["oee"] < 1
        assert s["unclassified_min"] == 0
        assert sum(s["minutes_by_reason"].values()) == pytest.approx(s["downtime_min"])
