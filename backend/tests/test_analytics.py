"""Аналитика по станкам: фильтры, страницы и честные метаданные.

Проверяем, что `/api/analytics/machines` не тянет всю историю: сводка считается только по
возвращённой странице смен, а `total_shifts` / `returned_shifts` / `truncated` говорят правду.
"""

from datetime import datetime, timedelta
from datetime import timezone as dt_timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import models
from tests.conftest import FIXTURES_DIR, S01_DIR

S10_DIR = FIXTURES_DIR / "S10"
PLANT_TZ = dt_timezone(timedelta(hours=5))


def _import_both(client: TestClient) -> None:
    client.post("/api/import", json={"path": str(S01_DIR)})
    client.post("/api/import", json={"path": str(S10_DIR)})


def _add_shifts(session: Session, machine_id: str, count: int, target_good: int = 1000) -> list[str]:
    """Дописывает count смен с более поздними датами — чтобы появилось что страничить.

    Состояний и качества у них нет: сводка по такой смене всё равно считается (неполная смена).
    """
    shift_ids = []
    for i in range(count):
        shift_id = f"X{i:02d}"
        start = datetime(2026, 11, 10 + i, 8, 0, tzinfo=PLANT_TZ)
        session.add(
            models.Shift(
                machine_id=machine_id,
                shift_id=shift_id,
                product="Корпус-2",
                start=start,
                end=start + timedelta(hours=8),
                planned_seconds=27000,
                ideal_cycle_s=30,
                active_cavities=2,
                target_good=target_good,
            )
        )
        shift_ids.append(shift_id)
    session.commit()
    return shift_ids


def test_default_page_lists_two_machines(client: TestClient) -> None:
    """Без параметров — прежняя картина S01 + S10, срезы честно помечены как полные."""
    _import_both(client)
    machines = {m["machine_id"]: m for m in client.get("/api/analytics/machines").json()}

    assert set(machines) == {"TPA-01", "TPA-02"}
    tpa1 = machines["TPA-01"]
    assert (tpa1["total_shifts"], tpa1["returned_shifts"], tpa1["shifts_count"]) == (1, 1, 1)
    assert tpa1["truncated"] is False
    assert (tpa1["avg_oee_pct"], tpa1["total_shortfall"]) == (76.0, 132)
    assert len(tpa1["shifts"]) == 1
    assert machines["TPA-02"]["incomplete_shifts"] == ["S10"]


def test_limit_and_offset_page(client: TestClient, session: Session) -> None:
    """limit/offset двигают страницу смен, total_shifts остаётся полным числом подходящих смен."""
    _import_both(client)
    _add_shifts(session, "TPA-01", 4)  # у TPA-01 теперь 5 смен, новые — синтетические

    first = client.get("/api/analytics/machines", params={"machine_id": "TPA-01", "limit": 2}).json()[0]
    assert (first["total_shifts"], first["returned_shifts"], first["shifts_count"]) == (5, 2, 2)
    assert first["truncated"] is True
    assert [s["shift_id"] for s in first["shifts"]] == ["X03", "X02"]  # новые сверху

    second = client.get("/api/analytics/machines", params={"machine_id": "TPA-01", "limit": 2, "offset": 2}).json()[0]
    assert [s["shift_id"] for s in second["shifts"]] == ["X01", "X00"]
    assert (second["total_shifts"], second["returned_shifts"]) == (5, 2)

    last = client.get("/api/analytics/machines", params={"machine_id": "TPA-01", "limit": 2, "offset": 4}).json()[0]
    assert [s["shift_id"] for s in last["shifts"]] == ["S01"]
    assert last["truncated"] is True  # хвост набора, но начало отрезано offset

    full = client.get("/api/analytics/machines", params={"machine_id": "TPA-01", "limit": 200}).json()[0]
    assert (full["total_shifts"], full["returned_shifts"], full["truncated"]) == (5, 5, False)
    assert [s["shift_id"] for s in full["shifts"]] == ["X03", "X02", "X01", "X00", "S01"]

    beyond = client.get("/api/analytics/machines", params={"machine_id": "TPA-01", "limit": 2, "offset": 100}).json()[0]
    assert (beyond["total_shifts"], beyond["returned_shifts"], beyond["shifts"]) == (5, 0, [])
    assert beyond["truncated"] is True


def test_limit_out_of_range_rejected(client: TestClient) -> None:
    """Границы пейджинга зафиксированы контрактом: 1..200 и offset >= 0."""
    _import_both(client)

    assert client.get("/api/analytics/machines", params={"limit": 0}).status_code == 422
    assert client.get("/api/analytics/machines", params={"limit": 201}).status_code == 422
    assert client.get("/api/analytics/machines", params={"offset": -1}).status_code == 422


def test_machine_id_filter(client: TestClient) -> None:
    _import_both(client)

    machines = client.get("/api/analytics/machines", params={"machine_id": "TPA-02"}).json()
    assert [m["machine_id"] for m in machines] == ["TPA-02"]
    assert machines[0]["shifts"][0]["shift_id"] == "S10"

    assert client.get("/api/analytics/machines", params={"machine_id": "NOPE"}).json() == []


def test_date_filter_excludes_shift(client: TestClient) -> None:
    """S01 — 1 ноября, S10 — 5 ноября; фильтр по дате оставляет только попадающие смены."""
    _import_both(client)

    after = client.get("/api/analytics/machines", params={"date_from": "2026-11-03"}).json()
    assert [m["machine_id"] for m in after] == ["TPA-02"]
    assert after[0]["shifts"][0]["shift_id"] == "S10"

    before = client.get("/api/analytics/machines", params={"date_to": "2026-11-02"}).json()
    assert [m["machine_id"] for m in before] == ["TPA-01"]
    assert before[0]["shifts"][0]["shift_id"] == "S01"

    # Границы включительные: обе смены попадают в диапазон
    both = client.get("/api/analytics/machines", params={"date_from": "2026-11-01", "date_to": "2026-11-05"}).json()
    assert {m["machine_id"]: m["total_shifts"] for m in both} == {"TPA-01": 1, "TPA-02": 1}


def test_limit_one_computes_only_returned_page(client: TestClient, session: Session) -> None:
    """Сводка считается только по возвращённой смене, а не по всем пяти.

    Синтетические смены дают target_good 1000 каждая: если бы считалась вся история,
    total_target_good вырос бы до 5500 (1500 у S01 + 4 × 1000).
    """
    _import_both(client)
    _add_shifts(session, "TPA-01", 4)

    machine = client.get("/api/analytics/machines", params={"machine_id": "TPA-01", "limit": 1}).json()[0]

    assert machine["total_shifts"] == 5
    assert machine["returned_shifts"] == 1
    assert len(machine["shifts"]) == 1
    assert machine["shifts"][0]["shift_id"] == "X03"
    assert machine["total_target_good"] == 1000  # только страница, история (5500) не посчитана
    assert machine["truncated"] is True
    # Средние — по странице; у синтетической смены нет данных, поэтому oee не определён
    assert machine["avg_oee"] is None
