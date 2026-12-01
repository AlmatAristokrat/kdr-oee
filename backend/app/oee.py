"""Расчёт OEE смены — чистые функции без обращения к БД.

Формулы кейса:
    planned_time      = planned_seconds (перерыв уже вычтен)
    downtime          = Σ длительностей STOP (строго по границам STOP)
    run_time          = planned_time − downtime
    Доступность       = run_time / planned_time
    Производительность = (ideal_cycle_s / active_cavities) × produced / run_time
    Качество          = good / produced,  good = produced − rejected
    OEE               = Доступность × Производительность × Качество
    Недовыпуск        = max(0, target_good − good)
    Теор. максимум    = planned_time / (ideal_cycle_s / active_cavities)

NO_SIGNAL (связь потеряна) не считается ни работой, ни остановкой: это время вычитается
из планового, и доступность с производительностью считаются по наблюдаемой части смены
(observed_planned = planned − no_signal). Покрытие = observed_planned / planned.
Округление — только при выводе.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime

CATEGORIES: tuple[str, ...] = ("поломка", "переналадка", "ожидание сырья", "иное")


@dataclass(frozen=True)
class StateSpan:
    record_id: str
    state: str  # RUN | STOP | BREAK | NO_SIGNAL
    start: datetime
    end: datetime | None  # None — состояние ещё длится (живой режим)


@dataclass(frozen=True)
class ShiftInput:
    """Всё, что нужно для расчёта одной смены."""

    start: datetime
    end: datetime
    planned_seconds: float
    ideal_cycle_s: float
    active_cavities: int
    target_good: int
    states: Sequence[StateSpan]
    break_seconds: float = 0.0
    produced: int | None = None  # из сводки качества
    rejected: int | None = None
    quality_scope: str | None = None
    cycles_produced: int | None = None  # сумма по cycles.csv — для сверки
    as_of: datetime | None = None  # момент, до которого считать открытые интервалы


@dataclass(frozen=True)
class OeeResult:
    # Время, секунды
    shift_duration_s: float
    break_s: float
    planned_s: float
    no_signal_s: float
    observed_planned_s: float
    downtime_s: float
    run_s: float
    # Потери выпуска из-за простоев при идеальном цикле, штуки
    lost_pieces_downtime: float
    # Выпуск, штуки
    target_good: int
    produced: int | None
    rejected: int | None
    good: int | None
    shortfall: int | None
    theoretical_max: float
    # Исходные величины
    ideal_cycle_s: float
    active_cavities: int
    ideal_time_per_piece_s: float
    ideal_time_s: float | None
    # Доли 0…1 без округления; None — если не посчитать (нет данных / деление на ноль)
    availability: float | None
    performance: float | None
    quality: float | None
    oee: float | None
    # Полнота данных
    coverage: float
    data_complete: bool
    quality_scope: str | None
    stops_count: int
    cycles_produced: int | None

    @property
    def cycles_match_quality(self) -> bool | None:
        if self.cycles_produced is None or self.produced is None:
            return None
        return self.cycles_produced == self.produced


def span_seconds(span: StateSpan, as_of: datetime | None = None) -> float:
    end = span.end if span.end is not None else as_of
    if end is None:
        return 0.0
    return max(0.0, (end - span.start).total_seconds())


def _ratio(numerator: float, denominator: float) -> float | None:
    return numerator / denominator if denominator > 0 else None


def compute_oee(data: ShiftInput) -> OeeResult:
    stops = [s for s in data.states if s.state == "STOP"]
    downtime_s = sum(span_seconds(s, data.as_of) for s in stops)
    no_signal_s = sum(span_seconds(s, data.as_of) for s in data.states if s.state == "NO_SIGNAL")

    planned_s = float(data.planned_seconds)
    observed_planned_s = max(0.0, planned_s - no_signal_s)
    run_s = max(0.0, observed_planned_s - downtime_s)

    ideal_per_piece = data.ideal_cycle_s / data.active_cavities
    lost_pieces_downtime = downtime_s / ideal_per_piece if ideal_per_piece > 0 else 0.0
    produced = data.produced
    good = produced - data.rejected if produced is not None and data.rejected is not None else None
    ideal_time_s = ideal_per_piece * produced if produced is not None else None

    availability = _ratio(run_s, observed_planned_s)
    performance = _ratio(ideal_time_s, run_s) if ideal_time_s is not None else None
    quality = _ratio(good, produced) if good is not None and produced is not None else None
    if availability is None or performance is None or quality is None:
        oee = None
    else:
        oee = availability * performance * quality

    return OeeResult(
        shift_duration_s=(data.end - data.start).total_seconds(),
        break_s=data.break_seconds,
        planned_s=planned_s,
        no_signal_s=no_signal_s,
        observed_planned_s=observed_planned_s,
        downtime_s=downtime_s,
        run_s=run_s,
        lost_pieces_downtime=lost_pieces_downtime,
        target_good=data.target_good,
        produced=produced,
        rejected=data.rejected,
        good=good,
        shortfall=max(0, data.target_good - good) if good is not None else None,
        theoretical_max=planned_s / ideal_per_piece,
        ideal_cycle_s=data.ideal_cycle_s,
        active_cavities=data.active_cavities,
        ideal_time_per_piece_s=ideal_per_piece,
        ideal_time_s=ideal_time_s,
        availability=availability,
        performance=performance,
        quality=quality,
        oee=oee,
        coverage=_ratio(observed_planned_s, planned_s) or 0.0,
        data_complete=no_signal_s == 0,
        quality_scope=data.quality_scope,
        stops_count=len(stops),
        cycles_produced=data.cycles_produced,
    )


def minutes_by_reason(
    stops: Iterable[StateSpan],
    final_categories: Mapping[str, str | None],
    as_of: datetime | None = None,
) -> tuple[dict[str, float], float]:
    """Минуты простоя по итоговой категории остановки. Возвращает (4 категории, неклассифицировано)."""
    result = dict.fromkeys(CATEGORIES, 0.0)
    unclassified = 0.0
    for stop in stops:
        minutes = span_seconds(stop, as_of) / 60
        category = final_categories.get(stop.record_id)
        if category in result:
            result[category] += minutes
        else:
            unclassified += minutes
    return result, unclassified


# --- Объяснение расчёта для экрана -----------------------------------------------------------


def _num(value: float | int | None, digits: int | None = None) -> str:
    """Число с десятичной запятой: целые без дробной части, иначе 2 знака (или digits)."""
    if value is None:
        return "—"
    if digits is not None:
        text = f"{value:.{digits}f}"
    elif float(value).is_integer():
        text = f"{value:.0f}"
    else:
        text = f"{value:.2f}"
    return text.replace(".", ",")


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{value * 100:.2f}".replace(".", ",") + " %"


def explain(r: OeeResult) -> list[str]:
    """Пошаговый расчёт с подставленными числами — чтобы мастер и жюри видели, откуда OEE."""
    planned_min, run_min = r.planned_s / 60, r.run_s / 60
    lines = [
        f"Плановое время: {_num(r.planned_s)} с = {_num(planned_min)} мин "
        f"(смена {_num(r.shift_duration_s / 60)} мин − перерыв {_num(r.break_s / 60)} мин)",
    ]
    if not r.data_complete:
        lines.append(
            f"Нет связи {_num(r.no_signal_s / 60)} мин — исключено из расчёта; "
            f"наблюдаемое плановое время {_num(r.observed_planned_s / 60)} мин, покрытие {_pct(r.coverage)}"
        )
    base_min = r.observed_planned_s / 60
    lines += [
        f"Время работы: {_num(base_min)} − {_num(r.downtime_s / 60)} = {_num(run_min)} мин",
        f"Доступность = {_num(run_min)} / {_num(base_min)} = {_pct(r.availability)}",
        f"Потери выпуска из-за простоев = {_num(r.downtime_s)} с / {_num(r.ideal_time_per_piece_s)} с/шт"
        f" = {_num(r.lost_pieces_downtime)} шт",
    ]
    if r.ideal_time_s is not None:
        lines.append(
            f"Производительность = {_num(r.ideal_time_per_piece_s)} с/шт × {_num(r.produced)} шт / {_num(r.run_s)} с"
            f" = {_num(r.ideal_time_s)} / {_num(r.run_s)} = {_pct(r.performance)}"
        )
    if r.good is not None:
        lines.append(f"Качество = {_num(r.good)} / {_num(r.produced)} = {_pct(r.quality)}")
    if r.oee is not None:
        lines.append(
            f"OEE = {_num(r.availability, 4)} × {_num(r.performance, 4)} × {_num(r.quality, 4)} = {_pct(r.oee)}"
        )
    lines.append(
        f"Теоретический максимум = {_num(r.planned_s)} с / {_num(r.ideal_time_per_piece_s)} с/шт"
        f" = {_num(r.theoretical_max)} шт"
    )
    if r.good is not None:
        line = f"Недовыпуск = max(0, {r.target_good} − {r.good}) = {r.shortfall} шт"
        if not r.data_complete:
            line += " (годные учтены только за время со связью — фактический недовыпуск может быть меньше)"
        lines.append(line)
    return lines
