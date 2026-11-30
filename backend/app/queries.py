"""Чтение данных смены из БД и сборка входов для чистых функций oee.py / matching.py."""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.ai.prompts import PROMPT_VERSION
from app.ai.types import StopContext
from app.matching import StopEvidence, match_stops
from app.oee import ShiftInput, StateSpan


class NotFoundError(Exception):
    """→ 404"""


class ConflictError(Exception):
    """→ 409"""


def get_shift(session: Session, shift_id: str, machine_id: str | None = None) -> models.Shift:
    stmt = select(models.Shift).where(models.Shift.shift_id == shift_id)
    if machine_id:
        stmt = stmt.where(models.Shift.machine_id == machine_id)
    shifts = session.scalars(stmt).all()
    if not shifts:
        raise NotFoundError(f"Смена {shift_id} не найдена")
    if len(shifts) > 1:
        machines = ", ".join(s.machine_id for s in shifts)
        raise ConflictError(f"Смена {shift_id} есть у нескольких станков ({machines}) — укажите ?machine_id=")
    return shifts[0]


def get_stop(session: Session, record_id: str) -> models.StateInterval:
    stop = session.get(models.StateInterval, record_id)
    if stop is None or stop.state != "STOP":
        raise NotFoundError(f"Остановка {record_id} не найдена")
    return stop


def _of_shift(model: type[models.Base], shift: models.Shift):
    return (model.machine_id == shift.machine_id) & (model.shift_id == shift.shift_id)


def load_states(session: Session, shift: models.Shift) -> list[models.StateInterval]:
    return list(
        session.scalars(
            select(models.StateInterval)
            .where(_of_shift(models.StateInterval, shift))
            .order_by(models.StateInterval.start)
        )
    )


def load_messages(session: Session, shift: models.Shift) -> list[models.MachineMessage]:
    return list(
        session.scalars(
            select(models.MachineMessage)
            .where(_of_shift(models.MachineMessage, shift))
            .order_by(models.MachineMessage.time)
        )
    )


def load_notes(session: Session, shift: models.Shift) -> list[models.MasterNote]:
    return list(
        session.scalars(
            select(models.MasterNote).where(_of_shift(models.MasterNote, shift)).order_by(models.MasterNote.start)
        )
    )


def to_spans(states: Sequence[models.StateInterval]) -> list[StateSpan]:
    return [StateSpan(record_id=s.record_id, state=s.state, start=s.start, end=s.end) for s in states]


def shift_input(
    session: Session,
    shift: models.Shift,
    states: Sequence[models.StateInterval] | None = None,
    as_of: datetime | None = None,
) -> ShiftInput:
    if states is None:
        states = load_states(session, shift)
    breaks = session.scalars(select(models.PlannedBreak).where(_of_shift(models.PlannedBreak, shift))).all()
    quality = session.get(models.QualityReport, (shift.machine_id, shift.shift_id))
    cycles_sum, cycles_count = session.execute(
        select(func.coalesce(func.sum(models.Cycle.produced), 0), func.count()).where(_of_shift(models.Cycle, shift))
    ).one()
    return ShiftInput(
        start=shift.start,
        end=shift.end,
        planned_seconds=shift.planned_seconds,
        ideal_cycle_s=shift.ideal_cycle_s,
        active_cavities=shift.active_cavities,
        target_good=shift.target_good,
        states=to_spans(states),
        break_seconds=sum((b.end - b.start).total_seconds() for b in breaks),
        produced=quality.produced if quality else None,
        rejected=quality.rejected if quality else None,
        quality_scope=quality.scope if quality else None,
        cycles_produced=int(cycles_sum) if cycles_count else None,
        as_of=as_of,
    )


def shift_evidence(session: Session, shift: models.Shift) -> dict[str, StopEvidence]:
    """Сообщения и заметки, привязанные к каждой остановке смены."""
    stops = [s for s in load_states(session, shift) if s.state == "STOP"]
    return match_stops(stops, load_messages(session, shift), load_notes(session, shift))


def classifications_for(session: Session, contexts: Sequence[StopContext]) -> dict[str, models.StopClassification]:
    """Результат ИИ, адресованный по содержимому: строка засчитывается, только если её input_hash
    совпадает с хешем текущего контекста остановки (ADR 0003).

    Поздняя запись устаревшего расчёта больше не подменяет вердикт: закрытие STOP и заметка мастера
    могут прийти одновременно, и вычисление по снимку без заметки завершится последним. Если строки
    с текущим хешем нет — остановки нет в результате, то есть «вердикта ещё нет».
    """
    if not contexts:
        return {}
    hashes = {ctx.record_id: ctx.input_hash(PROMPT_VERSION) for ctx in contexts}
    rows = session.scalars(
        select(models.StopClassification)
        .where(models.StopClassification.stop_record_id.in_(list(hashes)))
        .order_by(models.StopClassification.created_at, models.StopClassification.id)
    )
    # Последняя из подходящих по хешу строк перезаписывает предыдущие
    return {row.stop_record_id: row for row in rows if row.input_hash == hashes[row.stop_record_id]}


def latest_classifications(session: Session, stop_ids: Sequence[str]) -> dict[str, models.StopClassification]:
    """Последняя записанная строка по каждой остановке — без проверки хеша.

    Источником вердикта не служит (гонка записи); оставлено для диагностики и сверки кеша.
    """
    if not stop_ids:
        return {}
    rows = session.scalars(
        select(models.StopClassification)
        .where(models.StopClassification.stop_record_id.in_(stop_ids))
        .order_by(models.StopClassification.created_at, models.StopClassification.id)
    )
    return {row.stop_record_id: row for row in rows}  # последний перезаписывает предыдущие


def decision_history(session: Session, stop_ids: Sequence[str]) -> dict[str, list[models.MasterDecision]]:
    """Все решения мастера по остановкам, от новых к старым."""
    result: dict[str, list[models.MasterDecision]] = {sid: [] for sid in stop_ids}
    if not stop_ids:
        return result
    rows = session.scalars(
        select(models.MasterDecision)
        .where(models.MasterDecision.stop_record_id.in_(stop_ids))
        .order_by(models.MasterDecision.decided_at.desc(), models.MasterDecision.id.desc())
    )
    for row in rows:
        result[row.stop_record_id].append(row)
    return result


def final_categories(session: Session, contexts: Sequence[StopContext]) -> dict[str, str | None]:
    """Итоговая категория: решение мастера, если есть, иначе актуальный по хешу ИИ, иначе None."""
    ai = classifications_for(session, contexts)
    stop_ids = [ctx.record_id for ctx in contexts]
    decisions = decision_history(session, stop_ids)
    return {
        sid: (decisions[sid][0].category if decisions[sid] else ai[sid].category if sid in ai else None)
        for sid in stop_ids
    }
