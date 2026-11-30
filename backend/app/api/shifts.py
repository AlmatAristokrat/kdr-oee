"""Смены: список, экран смены (summary), таймлайн, журнал остановок."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app.db import get_session
from app.oee import OeeResult, compute_oee, explain, minutes_by_reason, span_seconds
from app.queries import (
    classifications_for,
    decision_history,
    final_categories,
    get_shift,
    load_messages,
    load_notes,
    load_states,
    shift_input,
    to_spans,
)
from app.schemas import (
    ErrorResponse,
    InputValue,
    ShiftListItem,
    ShiftReasons,
    ShiftSummary,
    StopListItem,
    Timeline,
    pct,
)
from app.stop_service import shift_contexts

router = APIRouter(tags=["смены"])

_ERRORS = {404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}}
MachineFilter = Query(default=None, description="Нужен, только если shift_id есть у нескольких станков")


def _minutes(seconds: float) -> float:
    return seconds / 60


def _inputs(r: OeeResult) -> dict[str, InputValue]:
    """Исходные величины с единицами — для объяснения расчёта."""
    items = {
        "planned_seconds": (r.planned_s, "с", "Плановое время (перерыв уже вычтен)"),
        "no_signal_s": (r.no_signal_s, "с", "Нет связи (исключено из расчёта)"),
        "observed_planned_s": (r.observed_planned_s, "с", "Наблюдаемое плановое время = плановое − нет связи"),
        "downtime_s": (r.downtime_s, "с", "Простои STOP"),
        "run_time_s": (r.run_s, "с", "Время работы = плановое − простои"),
        "ideal_cycle_s": (r.ideal_cycle_s, "с", "Идеальный цикл"),
        "active_cavities": (r.active_cavities, "шт", "Активные гнёзда"),
        "ideal_time_per_piece_s": (r.ideal_time_per_piece_s, "с/шт", "Идеальное время на изделие = цикл / гнёзда"),
        "ideal_time_s": (r.ideal_time_s, "с", "Идеальное время на весь выпуск"),
        "produced": (r.produced, "шт", "Выпуск всего"),
        "rejected": (r.rejected, "шт", "Брак"),
        "good": (r.good, "шт", "Годные = выпуск − брак"),
    }
    return {k: InputValue(value=v, unit=u, label=label) for k, (v, u, label) in items.items()}


def build_summary(session: Session, shift: models.Shift) -> ShiftSummary:
    states = load_states(session, shift)
    result = compute_oee(shift_input(session, shift, states))
    contexts = shift_contexts(session, shift, states)
    stops = [s for s in to_spans(states) if s.state == "STOP"]
    by_reason, unclassified = minutes_by_reason(stops, final_categories(session, contexts))

    return ShiftSummary(
        machine_id=shift.machine_id,
        shift_id=shift.shift_id,
        product=shift.product,
        start=shift.start,
        end=shift.end,
        target_good=result.target_good,
        good=result.good,
        produced=result.produced,
        rejected=result.rejected,
        shortfall=result.shortfall,
        theoretical_max=result.theoretical_max,
        quality_scope=result.quality_scope,
        shift_duration_min=_minutes(result.shift_duration_s),
        break_min=_minutes(result.break_s),
        planned_min=_minutes(result.planned_s),
        observed_planned_min=_minutes(result.observed_planned_s),
        downtime_min=_minutes(result.downtime_s),
        run_min=_minutes(result.run_s),
        availability=result.availability,
        performance=result.performance,
        quality=result.quality,
        oee=result.oee,
        availability_pct=pct(result.availability),
        performance_pct=pct(result.performance),
        quality_pct=pct(result.quality),
        oee_pct=pct(result.oee),
        stops_count=result.stops_count,
        minutes_by_reason=by_reason,
        unclassified_min=unclassified,
        coverage_pct=pct(result.coverage) or 0.0,
        no_signal_min=_minutes(result.no_signal_s),
        data_complete=result.data_complete,
        cycles_produced=result.cycles_produced,
        cycles_match_quality=result.cycles_match_quality,
        inputs=_inputs(result),
        calculation=explain(result),
    )


def shift_reasons(session: Session, shift: models.Shift) -> ShiftReasons:
    summary = build_summary(session, shift)
    return ShiftReasons(
        shift_id=summary.shift_id,
        downtime_min=summary.downtime_min,
        oee=summary.oee,
        oee_pct=summary.oee_pct,
        minutes_by_reason=summary.minutes_by_reason,
        unclassified_min=summary.unclassified_min,
    )


@router.get("/shifts", operation_id="listShifts", summary="Список смен", response_model=list[ShiftListItem])
def list_shifts(
    machine_id: str | None = Query(default=None, description="Фильтр по станку"),
    session: Session = Depends(get_session),
) -> list[ShiftListItem]:
    stmt = select(models.Shift).order_by(models.Shift.start, models.Shift.machine_id)
    if machine_id:
        stmt = stmt.where(models.Shift.machine_id == machine_id)
    items = []
    for shift in session.scalars(stmt):
        r = compute_oee(shift_input(session, shift))
        items.append(
            ShiftListItem(
                machine_id=shift.machine_id,
                shift_id=shift.shift_id,
                product=shift.product,
                start=shift.start,
                end=shift.end,
                oee=r.oee,
                oee_pct=pct(r.oee),
                data_complete=r.data_complete,
                coverage_pct=pct(r.coverage) or 0.0,
            )
        )
    return items


@router.get(
    "/shifts/{shift_id}/summary",
    operation_id="getShiftSummary",
    summary="Экран смены: план/факт, OEE, причины простоев",
    response_model=ShiftSummary,
    responses=_ERRORS,
)
def get_summary(
    shift_id: str, machine_id: str | None = MachineFilter, session: Session = Depends(get_session)
) -> ShiftSummary:
    return build_summary(session, get_shift(session, shift_id, machine_id))


@router.get(
    "/shifts/{shift_id}/timeline",
    operation_id="getShiftTimeline",
    summary="Интервалы состояний для таймлайна",
    response_model=Timeline,
    responses=_ERRORS,
)
def get_timeline(
    shift_id: str, machine_id: str | None = MachineFilter, session: Session = Depends(get_session)
) -> Timeline:
    shift = get_shift(session, shift_id, machine_id)
    intervals = [
        {
            "record_id": s.record_id,
            "state": s.state,
            "start": s.start,
            "end": s.end,
            "duration_min": _minutes((s.end - s.start).total_seconds()) if s.end else None,
        }
        for s in load_states(session, shift)
    ]
    return Timeline.model_validate(
        {
            "machine_id": shift.machine_id,
            "shift_id": shift.shift_id,
            "start": shift.start,
            "end": shift.end,
            "intervals": intervals,
            "messages": [
                {"record_id": m.record_id, "time": m.time, "text": m.text} for m in load_messages(session, shift)
            ],
            "notes": [
                {"record_id": n.record_id, "start": n.start, "end": n.end, "text": n.text}
                for n in load_notes(session, shift)
            ],
        }
    )


@router.get(
    "/shifts/{shift_id}/stops",
    operation_id="listShiftStops",
    summary="Журнал остановок смены",
    response_model=list[StopListItem],
    responses=_ERRORS,
)
def get_stops(
    shift_id: str, machine_id: str | None = MachineFilter, session: Session = Depends(get_session)
) -> list[StopListItem]:
    shift = get_shift(session, shift_id, machine_id)
    states = load_states(session, shift)
    contexts = shift_contexts(session, shift, states)
    stops = [s for s in to_spans(states) if s.state == "STOP"]
    ids = [s.record_id for s in stops]
    ai = classifications_for(session, contexts)
    decisions = decision_history(session, ids)
    finals = final_categories(session, contexts)
    return [
        StopListItem(
            record_id=s.record_id,
            start=s.start,
            end=s.end,
            duration_min=_minutes(span_seconds(s)),
            ai_category=ai[s.record_id].category if s.record_id in ai else None,
            final_category=finals[s.record_id],
            decided_by_master=bool(decisions[s.record_id]),
            needs_clarification=ai[s.record_id].needs_clarification if s.record_id in ai else False,
        )
        for s in stops
    ]
