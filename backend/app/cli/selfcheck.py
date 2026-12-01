"""Сверка расчёта с числами, опубликованными в кейсе: `python -m app.cli.selfcheck`.

Берёт эталонную смену `data/seed/S01`, считает всё тем же кодом, что и API, и сравнивает с
контрольной сменой из задания: 480 мин смены, перерыв 30 мин, плановое 450, простой 50,
работа 400, доступность 88,89 %, производительность 90 %, качество 95 %, OEE 76 %,
план 1500, факт 1368, недовыпуск 132, теоретический максимум 1800.

Работает на временной базе рядом с рабочей и без сети: база создаётся и удаляется самим
selfcheck, поэтому рабочая база и её данные не затрагиваются. Выход 1 — если хотя бы одно
число разошлось.
"""

import os
import sys

from app.cli.db import drop_database, ensure_database, temporary_url
from app.config import get_settings

_TEMP_URL = temporary_url(get_settings().database_url, prefix="oee_selfcheck_")
ensure_database(_TEMP_URL)
os.environ["DATABASE_URL"] = _TEMP_URL
os.environ["AUTO_IMPORT_ON_START"] = "false"
os.environ["AUTO_MIGRATE"] = "false"
os.environ["LLM_PROVIDER"] = "none"  # числа не зависят от модели
get_settings.cache_clear()

from app.api.shifts import build_summary  # noqa: E402
from app.cli.migrate import upgrade  # noqa: E402
from app.db import SessionLocal, engine  # noqa: E402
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
    try:
        upgrade("head")
        with SessionLocal() as session:
            import_path(session, SEED)
            summary = build_summary(session, get_shift(session, "S01"))
            stops = {stop["record_id"]: stop["duration_min"] for stop in _stops(session, "S01")}
        return _report(summary, stops)
    finally:
        engine.dispose()
        try:
            drop_database(_TEMP_URL)
        except Exception as exc:  # не маскируем исходную ошибку расчёта
            print(f"Временную базу удалить не удалось: {type(exc).__name__}", file=sys.stderr)


def _report(summary, stops: dict[str, float]) -> int:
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
