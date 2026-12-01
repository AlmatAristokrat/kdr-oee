"""Аналитика: сравнение станков по сменам и замедленные циклы (потери производительности)."""

from datetime import datetime, timedelta
from statistics import mean

from fastapi import APIRouter, Query
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from app import models
from app.api.shifts import build_summary
from app.config import get_settings, plant_tz
from app.dependencies import SessionDep
from app.oee import CATEGORIES, compute_oee
from app.queries import get_shift, shift_input
from app.schemas import (
    ErrorResponse,
    MachineAnalytics,
    MachineShiftItem,
    SlowCycleItem,
    SlowCyclesResponse,
    SlowPeriod,
    pct,
)

router = APIRouter(tags=["аналитика"])


def _avg(values: list[float | None]) -> float | None:
    known = [v for v in values if v is not None]
    return mean(known) if known else None


def _as_plant_datetime(value: datetime | None) -> datetime | None:
    """Наивное время из ISO-даты считаем временем завода — так его вводит мастер в фильтре."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=plant_tz())


def _shift_filters(
    machine_id: str | None, date_from: datetime | None, date_to: datetime | None
) -> list[ColumnElement[bool]]:
    """Условия отбора смен: станок и период по `Shift.start`.

    `date_to` — включительно; если пришла только дата (00:00), в период входит весь этот день.
    """
    date_from, date_to = _as_plant_datetime(date_from), _as_plant_datetime(date_to)
    conditions: list[ColumnElement[bool]] = []
    if machine_id:
        conditions.append(models.Shift.machine_id == machine_id)
    if date_from is not None:
        conditions.append(models.Shift.start >= date_from)
    if date_to is not None:
        if date_to == date_to.replace(hour=0, minute=0, second=0, microsecond=0):
            conditions.append(models.Shift.start < date_to + timedelta(days=1))
        else:
            conditions.append(models.Shift.start <= date_to)
    return conditions


def _shift_page(
    session: Session, filters: list[ColumnElement[bool]], machine_id: str, limit: int, offset: int
) -> list[models.Shift]:
    """Страница смен одного станка: новые сверху, объём ограничен `limit`.

    Индексы проверены планами SQLite: без фильтра по станку и в диапазоне дат порядок берётся
    из `ix_shifts_start` («SCAN/SEARCH shifts USING INDEX ix_shifts_start»), с фильтром по станку —
    поиск по первичному ключу и сортировка только строк этого станка. Новый индекс не нужен;
    для сеточного роста истории в пилоте пригодится составной `(machine_id, start)`.
    """
    return list(
        session.scalars(
            select(models.Shift)
            .where(*filters, models.Shift.machine_id == machine_id)
            .order_by(models.Shift.start.desc(), models.Shift.machine_id)
            .limit(limit)
            .offset(offset)
        )
    )


@router.get(
    "/analytics/machines",
    operation_id="getMachineAnalytics",
    summary="Сравнение OEE по станкам и сменам",
    description="Смены фильтруются по станку и периоду (по `start`), список смен каждого станка отдаётся "
    "страницей `limit`/`offset` (новые сверху). Сводка считается только по возвращённой странице: "
    "сколько смен всего подходит под фильтры — в `total_shifts`, сколько посчитано — в `returned_shifts`, "
    "признак усечения списка — `truncated`.",
    response_model=list[MachineAnalytics],
)
def machines(
    session: SessionDep,
    machine_id: str | None = Query(default=None, description="Фильтр по станку"),
    date_from: datetime | None = Query(
        default=None, description="Начало периода включительно по времени начала смены (ISO дата или дата-время)"
    ),
    date_to: datetime | None = Query(
        default=None, description="Конец периода включительно по времени начала смены (ISO дата или дата-время)"
    ),
    limit: int = Query(default=50, ge=1, le=200, description="Смен на станок в ответе (1..200)"),
    offset: int = Query(default=0, ge=0, description="Сдвиг страницы смен внутри каждого станка"),
) -> list[MachineAnalytics]:
    filters = _shift_filters(machine_id, date_from, date_to)

    # Сколько смен подходит под фильтры по каждому станку — один агрегатный запрос вместо всей истории
    totals: dict[str, int] = dict(
        session.execute(
            select(models.Shift.machine_id, func.count())
            .where(*filters)
            .group_by(models.Shift.machine_id)
            .order_by(models.Shift.machine_id)
        ).all()
    )

    result = []
    for mid, total_shifts in totals.items():
        page = _shift_page(session, filters, mid, limit, offset)
        # Сводка считается только по сменам страницы: работа ограничена limit, а не всей историей
        summaries = [build_summary(session, shift) for shift in page]
        returned_shifts = len(summaries)
        reasons = {c: sum(s.minutes_by_reason[c] for s in summaries) for c in CATEGORIES}
        avg_oee = _avg([s.oee for s in summaries])
        result.append(
            MachineAnalytics(
                machine_id=mid,
                products=sorted({s.product for s in summaries}),
                shifts_count=returned_shifts,
                total_shifts=total_shifts,
                returned_shifts=returned_shifts,
                truncated=offset > 0 or returned_shifts < total_shifts,  # в ответе не весь набор смен
                avg_oee=avg_oee,
                avg_availability=_avg([s.availability for s in summaries]),
                avg_performance=_avg([s.performance for s in summaries]),
                avg_quality=_avg([s.quality for s in summaries]),
                avg_oee_pct=pct(avg_oee),
                total_target_good=sum(s.target_good for s in summaries),
                total_good=sum(s.good or 0 for s in summaries),
                total_shortfall=sum(s.shortfall or 0 for s in summaries),
                total_downtime_min=sum(s.downtime_min for s in summaries),
                minutes_by_reason=reasons,
                incomplete_shifts=[s.shift_id for s in summaries if not s.data_complete],
                shifts=[
                    MachineShiftItem(
                        shift_id=s.shift_id,
                        product=s.product,
                        start=s.start,
                        oee=s.oee,
                        availability=s.availability,
                        performance=s.performance,
                        quality=s.quality,
                        oee_pct=s.oee_pct,
                        good=s.good,
                        target_good=s.target_good,
                        shortfall=s.shortfall,
                        downtime_min=s.downtime_min,
                        data_complete=s.data_complete,
                        coverage_pct=s.coverage_pct,
                    )
                    for s in summaries
                ],
            )
        )
    return result


@router.get(
    "/shifts/{shift_id}/slow-cycles",
    operation_id="getSlowCycles",
    summary="Замедленные циклы смены",
    description="Циклы длиннее ideal_cycle_s × ratio. Потерянное время пересчитано в изделия: "
    "столько можно было бы сделать за это время при идеальном цикле.",
    response_model=SlowCyclesResponse,
    responses={404: {"model": ErrorResponse}},
)
def slow_cycles(
    session: SessionDep,
    shift_id: str,
    ratio: float | None = Query(default=None, gt=1, description="Порог; по умолчанию SLOW_CYCLE_RATIO из .env"),
    machine_id: str | None = Query(default=None),
) -> SlowCyclesResponse:
    shift = get_shift(session, shift_id, machine_id)
    ratio = ratio or get_settings().slow_cycle_ratio
    threshold = shift.ideal_cycle_s * ratio
    cycles = session.scalars(
        select(models.Cycle)
        .where(models.Cycle.machine_id == shift.machine_id, models.Cycle.shift_id == shift.shift_id)
        .order_by(models.Cycle.cycle_no)
    ).all()
    slow = [c for c in cycles if c.duration_s > threshold]

    # Подряд идущие медленные циклы — один период замедления
    periods: list[SlowPeriod] = []
    group: list[models.Cycle] = []
    for c in [*slow, None]:
        if group and (c is None or c.cycle_no != group[-1].cycle_no + 1):
            periods.append(
                SlowPeriod(
                    from_cycle=group[0].cycle_no,
                    to_cycle=group[-1].cycle_no,
                    start=group[0].end - timedelta(seconds=group[0].duration_s),
                    end=group[-1].end,
                    cycles=len(group),
                    avg_duration_s=mean(g.duration_s for g in group),
                    lost_s=sum(g.duration_s - shift.ideal_cycle_s for g in group),
                )
            )
            group = []
        if c is not None:
            group.append(c)

    lost = sum(c.duration_s - shift.ideal_cycle_s for c in slow)
    oee = compute_oee(shift_input(session, shift))
    return SlowCyclesResponse(
        shift_id=shift.shift_id,
        ideal_cycle_s=shift.ideal_cycle_s,
        ratio=ratio,
        threshold_s=threshold,
        cycles_total=len(cycles),
        slow_cycles_count=len(slow),
        lost_seconds=lost,
        lost_pieces_equiv=lost / oee.ideal_time_per_piece_s,
        performance_loss_s=oee.run_s - oee.ideal_time_s if oee.ideal_time_s is not None else None,
        periods=periods,
        items=[
            SlowCycleItem(
                cycle_no=c.cycle_no, end=c.end, duration_s=c.duration_s, excess_s=c.duration_s - shift.ideal_cycle_s
            )
            for c in slow
        ],
    )
