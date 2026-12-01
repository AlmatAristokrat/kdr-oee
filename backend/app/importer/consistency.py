"""Сверки по итоговому состоянию БД после записи: (ошибки, предупреждения)."""

import itertools
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.config import fmt_hm
from app.importer.errors import ImportIssue
from app.matching import unmatched_messages, unmatched_notes

# Допуск при сверке длительностей (секунды)
_TOLERANCE_S = 1.0


def _shift_filter(model: type[models.Base], machine_id: str, shift_id: str) -> Any:
    return (model.machine_id == machine_id) & (model.shift_id == shift_id)


def check_shift_consistency(
    session: Session,
    machine_id: str,
    shift_id: str,
) -> tuple[list[ImportIssue], list[ImportIssue]]:
    """Проверка итогового состояния смены в БД. Возвращает (ошибки, предупреждения)."""
    errors: list[ImportIssue] = []
    warnings: list[ImportIssue] = []
    loc = {"machine_id": machine_id, "shift_id": shift_id}

    shift = session.get(models.Shift, (machine_id, shift_id))
    if shift is None:
        return errors, warnings

    states = session.scalars(
        select(models.StateInterval)
        .where(_shift_filter(models.StateInterval, machine_id, shift_id))
        .order_by(models.StateInterval.start)
    ).all()
    breaks = session.scalars(
        select(models.PlannedBreak).where(_shift_filter(models.PlannedBreak, machine_id, shift_id))
    ).all()

    # Пересечения интервалов состояний — ошибка: одна и та же минута не может быть и работой, и остановкой
    for prev, cur in itertools.pairwise(states):
        if prev.end is None or prev.end > cur.start:
            errors.append(
                ImportIssue(
                    "states_overlap",
                    f"Интервалы {prev.record_id} и {cur.record_id} пересекаются "
                    f"({fmt_hm(cur.start)} < конец {prev.record_id})",
                    file="states.csv",
                    **loc,
                )
            )

    for s in states:
        if s.start < shift.start or (s.end is not None and s.end > shift.end):
            warnings.append(
                ImportIssue(
                    "state_outside_shift",
                    f"Интервал {s.record_id} выходит за границы смены {fmt_hm(shift.start)}–{fmt_hm(shift.end)}",
                    file="states.csv",
                    **loc,
                )
            )

    if states:
        cursor = shift.start
        for s in states:
            if s.start > cursor:
                warnings.append(
                    ImportIssue(
                        "states_gap",
                        f"Нет данных о состоянии {fmt_hm(cursor)}–{fmt_hm(s.start)}",
                        file="states.csv",
                        **loc,
                    )
                )
            if s.end is not None:
                cursor = max(cursor, s.end)
        if cursor < shift.end:
            warnings.append(
                ImportIssue(
                    "states_gap",
                    f"Нет данных о состоянии {fmt_hm(cursor)}–{fmt_hm(shift.end)}",
                    file="states.csv",
                    **loc,
                )
            )

    # planned_seconds должен быть «смена минус перерывы»
    duration_s = (shift.end - shift.start).total_seconds()
    break_s = sum((b.end - b.start).total_seconds() for b in breaks)
    if abs(duration_s - break_s - shift.planned_seconds) > _TOLERANCE_S:
        warnings.append(
            ImportIssue(
                "planned_seconds_mismatch",
                f"planned_seconds = {shift.planned_seconds} с, а длительность смены минус перерывы = "
                f"{duration_s - break_s:.0f} с. В расчёте используется planned_seconds",
                file="shifts.csv",
                **loc,
            )
        )

    break_state_s = sum((s.end - s.start).total_seconds() for s in states if s.state == "BREAK" and s.end)
    if states and abs(break_state_s - break_s) > _TOLERANCE_S:
        warnings.append(
            ImportIssue(
                "breaks_mismatch",
                f"BREAK в журнале состояний — {break_state_s / 60:.0f} мин, "
                f"по расписанию перерывов — {break_s / 60:.0f} мин",
                file="states.csv",
                **loc,
            )
        )

    no_signal_s = sum((s.end - s.start).total_seconds() for s in states if s.state == "NO_SIGNAL" and s.end)
    if no_signal_s > 0:
        coverage = 100 * (1 - no_signal_s / shift.planned_seconds)
        warnings.append(
            ImportIssue(
                "incomplete_shift",
                f"Неполная смена: нет связи {no_signal_s / 60:.0f} мин, покрытие данными {coverage:.2f} %",
                file="states.csv",
                **loc,
            )
        )

    # Сверка выпуска: сумма по циклам дублирует сводку качества
    quality = session.get(models.QualityReport, (machine_id, shift_id))
    cycles_sum, cycles_count = session.execute(
        select(func.coalesce(func.sum(models.Cycle.produced), 0), func.count()).where(
            _shift_filter(models.Cycle, machine_id, shift_id)
        )
    ).one()
    if quality is None:
        if states:
            warnings.append(
                ImportIssue(
                    "quality_missing", "Нет сводки качества — качество и OEE не рассчитать", file="quality.csv", **loc
                )
            )
    elif cycles_count and cycles_sum != quality.produced:
        warnings.append(
            ImportIssue(
                "cycles_mismatch",
                f"Сумма produced по циклам ({cycles_sum}) не совпадает со сводкой качества ({quality.produced})",
                file="cycles.csv",
                **loc,
            )
        )

    # Сообщения и заметки, которые не удалось привязать ни к одной остановке
    stops = [s for s in states if s.state == "STOP"]
    messages = session.scalars(
        select(models.MachineMessage).where(_shift_filter(models.MachineMessage, machine_id, shift_id))
    ).all()
    notes = session.scalars(
        select(models.MasterNote).where(_shift_filter(models.MasterNote, machine_id, shift_id))
    ).all()
    for m in unmatched_messages(stops, messages):
        warnings.append(
            ImportIssue(
                "message_outside_stop",
                f"Сообщение {m.record_id} ({fmt_hm(m.time)}) не попадает ни в одну остановку",
                file="messages.csv",
                **loc,
            )
        )
    for n in unmatched_notes(stops, notes):
        warnings.append(
            ImportIssue(
                "note_outside_stop",
                f"Заметка {n.record_id} ({fmt_hm(n.start)}–{fmt_hm(n.end)}) не пересекается ни с одной остановкой",
                file="notes.csv",
                **loc,
            )
        )

    return errors, warnings
