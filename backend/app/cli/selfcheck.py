"""Сверка расчёта с числами, опубликованными в кейсе: `python -m app.cli.selfcheck`.

Берёт эталонную смену `data/seed/S01`, считает всё тем же кодом, что и API, и сравнивает с
контрольной сменой из задания: 480 мин смены, перерыв 30 мин, плановое 450, простой 50,
работа 400, доступность 88,89 %, производительность 90 %, качество 95 %, OEE 76 %,
план 1500, факт 1368, недовыпуск 132, теоретический максимум 1800.

Работает на временной БД и без сети: окружение выставляется до импорта приложения, поэтому
рабочая база и настройки не затрагиваются. Выход 1 — если хотя бы одно число разошлось.
"""

import os
import sys
import tempfile
from pathlib import Path

_TMP_DIR = Path(tempfile.mkdtemp(prefix="oee-selfcheck-"))
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DIR / 'selfcheck.db'}"
os.environ["AUTO_IMPORT_ON_START"] = "false"
os.environ["AUTO_MIGRATE"] = "false"
os.environ["LLM_PROVIDER"] = "none"  # числа не зависят от модели

from app.api.shifts import build_summary  # noqa: E402
from app.db import SessionLocal, init_db  # noqa: E402
from app.importer import import_path  # noqa: E402
from app.queries import get_shift  # noqa: E402

SEED = "data/seed/S01"

# Значения — из раздела «Контрольная смена для демонстрации» в задании
EXPECTED: dict[str, float] = {
    "shift_duration_min": 480,
    "break_min": 30,
    "planned_min": 450,
    "downtime_min": 50,
    "run_min": 400,
    "availability_pct": 88.8889,
    "performance_pct": 90.0,
    "quality_pct": 95.0,
    "oee_pct": 76.0,
    "target_good": 1500,
    "produced": 1440,
    "rejected": 72,
    "good": 1368,
    "shortfall": 132,
    "theoretical_max": 1800,
    "lost_pieces_downtime": 200,
    "cycles_produced": 1440,
}


def main() -> int:
    init_db()
    with SessionLocal() as session:
        import_path(session, SEED)
        summary = build_summary(session, get_shift(session, "S01"))
        stops = {stop["record_id"]: stop["duration_min"] for stop in _stops(session, "S01")}

    actual = {
        "shift_duration_min": summary.shift_duration_min,
        "break_min": summary.break_min,
        "planned_min": summary.planned_min,
        "downtime_min": summary.downtime_min,
        "run_min": summary.run_min,
        "availability_pct": summary.availability_pct,
        "performance_pct": summary.performance_pct,
        "quality_pct": summary.quality_pct,
        "oee_pct": summary.oee_pct,
        "target_good": summary.target_good,
        "produced": summary.produced,
        "rejected": summary.rejected,
        "good": summary.good,
        "shortfall": summary.shortfall,
        "theoretical_max": summary.theoretical_max,
        "lost_pieces_downtime": summary.lost_pieces_downtime,
        "cycles_produced": summary.cycles_produced,
    }

    failures = 0
    print(f"{'показатель':<20}{'кейс':>10}{'расчёт':>12}")
    for field, expected in EXPECTED.items():
        value = actual[field]
        ok = value is not None and abs(float(value) - expected) < 1e-4
        failures += 0 if ok else 1
        print(f"{'✓' if ok else '✗'} {field:<18}{expected:>10}{('—' if value is None else round(float(value), 4)):>12}")

    print()
    for record_id, expected_min in (("S01-D0", 30.0), ("S01-D2", 20.0)):
        value = stops.get(record_id)
        ok = value is not None and abs(value - expected_min) < 1e-4
        failures += 0 if ok else 1
        label = f"остановка {record_id}"
        print(f"{'✓' if ok else '✗'} {label:<18}{expected_min:>10}{('—' if value is None else value):>12}")

    print()
    if failures:
        print(f"Расхождений: {failures}")
        return 1
    print("Расчёт совпадает с контрольной сменой кейса")
    return 0


def _stops(session, shift_id: str) -> list[dict]:
    """Остановки смены с длительностью по границам STOP — без HTTP-слоя."""
    from app.oee import span_seconds
    from app.queries import load_states, to_spans

    shift = get_shift(session, shift_id)
    return [
        {"record_id": span.record_id, "duration_min": span_seconds(span) / 60}
        for span in to_spans(load_states(session, shift))
        if span.state == "STOP"
    ]


if __name__ == "__main__":
    sys.exit(main())
