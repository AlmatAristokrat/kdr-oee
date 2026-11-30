"""Приём живых событий (эмулятор ТПА или шлюз сбора данных) и живые показатели смены.

Событие — одна запись в момент её возникновения:
- state   — началось новое состояние (предыдущее открытое закрывается этим временем); state=END закрывает последнее;
- cycle   — завершён цикл;
- message — сообщение контроллера;
- note    — заметка мастера;
- quality — сводка ОТК (обычно в конце смены).
Данные пишутся в те же таблицы, что и импорт CSV, поэтому summary/stops/timeline работают без изменений.
"""

import asyncio
import logging
from collections import defaultdict
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import WebSocket
from pydantic import AwareDatetime, BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.queries import get_shift, load_states, to_spans

log = logging.getLogger(__name__)

EventType = Literal["state", "cycle", "message", "note", "quality"]
# Порядок при одинаковом времени: цикл, закончившийся на границе, относится к предыдущему состоянию
EVENT_ORDER: dict[str, int] = {"cycle": 0, "state": 1, "message": 2, "note": 3, "quality": 4}


class EventIn(BaseModel):
    type: EventType
    machine_id: str = Field(min_length=1)
    shift_id: str = Field(min_length=1)
    time: AwareDatetime
    payload: dict[str, Any] = Field(default_factory=dict)


class StatePayload(BaseModel):
    state: Literal["RUN", "STOP", "BREAK", "NO_SIGNAL", "END"]
    record_id: str | None = None
    end: AwareDatetime | None = None


class CyclePayload(BaseModel):
    cycle_no: Annotated[int, Field(ge=1)]
    duration_s: Annotated[float, Field(gt=0)]
    produced: Annotated[int, Field(ge=0)]


class MessagePayload(BaseModel):
    record_id: str = Field(min_length=1)
    message: str = Field(min_length=1)


class NotePayload(BaseModel):
    record_id: str = Field(min_length=1)
    start: AwareDatetime
    end: AwareDatetime
    comment: str = Field(min_length=1)


class QualityPayload(BaseModel):
    scope: Literal["whole_shift", "observed_cycles_only"] = "whole_shift"
    produced: Annotated[int, Field(ge=0)]
    rejected: Annotated[int, Field(ge=0)]


class EventError(Exception):
    """Событие некорректно → 422."""


def _payload(model: type[BaseModel], event: EventIn) -> Any:
    try:
        return model.model_validate(event.payload)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise EventError(f"payload события {event.type}: {'.'.join(map(str, first['loc']))} — {first['msg']}") from exc


def _open_interval(session: Session, shift: models.Shift) -> models.StateInterval | None:
    return session.scalar(
        select(models.StateInterval)
        .where(
            models.StateInterval.machine_id == shift.machine_id,
            models.StateInterval.shift_id == shift.shift_id,
            models.StateInterval.end.is_(None),
        )
        .order_by(models.StateInterval.start.desc())
    )


def _apply_state(session: Session, shift: models.Shift, event: EventIn) -> bool:
    """Возвращает True, если закрылась остановка STOP (её можно классифицировать)."""
    p = _payload(StatePayload, event)
    closed_stop = False
    current = _open_interval(session, shift)
    if current is not None and current.record_id != p.record_id:
        if event.time <= current.start:
            raise EventError(f"Время {event.time.isoformat()} не позже начала открытого интервала {current.record_id}")
        current.end = event.time
        closed_stop = current.state == "STOP"
    if p.state == "END":
        return closed_stop

    if p.end is not None and p.end <= event.time:
        raise EventError("payload.end должен быть позже time")
    record_id = p.record_id or f"{shift.shift_id}-EV-{int(event.time.timestamp())}"
    interval = session.get(models.StateInterval, record_id)
    if interval is None:
        session.add(
            models.StateInterval(
                record_id=record_id,
                machine_id=shift.machine_id,
                shift_id=shift.shift_id,
                start=event.time,
                end=p.end,
                state=p.state,
            )
        )
    else:  # повтор того же события — идемпотентно
        interval.start, interval.end, interval.state = event.time, p.end, p.state
    return closed_stop or (p.state == "STOP" and p.end is not None)


def _apply_cycle(session: Session, shift: models.Shift, event: EventIn) -> None:
    p = _payload(CyclePayload, event)
    session.merge(
        models.Cycle(
            machine_id=shift.machine_id,
            shift_id=shift.shift_id,
            cycle_no=p.cycle_no,
            end=event.time,
            duration_s=p.duration_s,
            produced=p.produced,
        )
    )


def _apply_message(session: Session, shift: models.Shift, event: EventIn) -> None:
    p = _payload(MessagePayload, event)
    session.merge(
        models.MachineMessage(
            record_id=p.record_id, machine_id=shift.machine_id, shift_id=shift.shift_id, time=event.time, text=p.message
        )
    )


def _apply_note(session: Session, shift: models.Shift, event: EventIn) -> None:
    p = _payload(NotePayload, event)
    if p.end <= p.start:
        raise EventError("Заметка: end должен быть позже start")
    session.merge(
        models.MasterNote(
            record_id=p.record_id,
            machine_id=shift.machine_id,
            shift_id=shift.shift_id,
            start=p.start,
            end=p.end,
            text=p.comment,
        )
    )


def _apply_quality(session: Session, shift: models.Shift, event: EventIn) -> None:
    p = _payload(QualityPayload, event)
    if p.rejected > p.produced:
        raise EventError("Брак больше выпуска")
    session.merge(
        models.QualityReport(
            machine_id=shift.machine_id,
            shift_id=shift.shift_id,
            scope=p.scope,
            produced=p.produced,
            rejected=p.rejected,
        )
    )


def apply_event(session: Session, event: EventIn) -> bool:
    """Сохраняет событие. Возвращает True, если изменились данные для классификации остановок."""
    shift = get_shift(session, event.shift_id, event.machine_id)
    if event.type == "state":
        evidence_changed = _apply_state(session, shift, event)
    elif event.type == "cycle":
        _apply_cycle(session, shift, event)
        evidence_changed = False
    elif event.type == "message":
        _apply_message(session, shift, event)
        evidence_changed = True
    elif event.type == "note":
        _apply_note(session, shift, event)
        evidence_changed = True
    else:
        _apply_quality(session, shift, event)
        evidence_changed = False
    session.commit()
    return evidence_changed


# --- Живые показатели ---------------------------------------------------------------------------


def _clipped_seconds(spans: list, as_of: datetime) -> float:
    total = 0.0
    for s in spans:
        if s.start >= as_of:
            continue
        end = as_of if s.end is None or s.end > as_of else s.end
        total += max(0.0, (end - s.start).total_seconds())
    return total


def latest_time(session: Session, shift: models.Shift) -> datetime:
    """Последний известный момент смены — для снимка при подключении к WebSocket."""
    of_shift = (models.StateInterval.machine_id == shift.machine_id) & (models.StateInterval.shift_id == shift.shift_id)
    candidates = [
        session.scalar(select(func.max(models.StateInterval.start)).where(of_shift)),
        session.scalar(select(func.max(models.StateInterval.end)).where(of_shift)),
        session.scalar(
            select(func.max(models.Cycle.end)).where(
                models.Cycle.machine_id == shift.machine_id, models.Cycle.shift_id == shift.shift_id
            )
        ),
    ]
    known = [c for c in candidates if c is not None]  # func.max сохраняет тип UTCDateTime — время aware
    return max(known) if known else shift.start


def live_metrics(session: Session, shift: models.Shift, as_of: datetime) -> dict[str, Any]:
    spans = to_spans(load_states(session, shift))
    started = [s for s in spans if s.start <= as_of]
    current = started[-1] if started else None
    if current is not None and current.end is not None and current.end <= as_of:
        current = None  # последний интервал уже закрыт (например, после END)
    produced, cycles_count = session.execute(
        select(func.coalesce(func.sum(models.Cycle.produced), 0), func.count()).where(
            models.Cycle.machine_id == shift.machine_id,
            models.Cycle.shift_id == shift.shift_id,
            models.Cycle.end <= as_of,
        )
    ).one()
    by_state = {
        state: _clipped_seconds([s for s in spans if s.state == state], as_of) for state in ("RUN", "STOP", "NO_SIGNAL")
    }
    worked = by_state["RUN"] + by_state["STOP"]
    return {
        "machine_id": shift.machine_id,
        "shift_id": shift.shift_id,
        "as_of": as_of,
        "current_state": current.state if current else None,
        "current_record_id": current.record_id if current else None,
        "current_state_since": current.start if current else None,
        "produced": int(produced),
        "cycles_count": int(cycles_count),
        "downtime_min": by_state["STOP"] / 60,
        "run_min": by_state["RUN"] / 60,
        "no_signal_min": by_state["NO_SIGNAL"] / 60,
        "stops_count": sum(1 for s in started if s.state == "STOP"),
        "availability_so_far": by_state["RUN"] / worked if worked > 0 else None,
    }


# --- WebSocket ----------------------------------------------------------------------------------


class ConnectionManager:
    """Подписчики WebSocket по сменам. Один процесс — для пилота на нескольких воркерах нужен брокер (Redis)."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[WebSocket]] = defaultdict(set)

    async def connect(self, shift_id: str, ws: WebSocket) -> None:
        await ws.accept()
        self._subscribers[shift_id].add(ws)

    def disconnect(self, shift_id: str, ws: WebSocket) -> None:
        self._subscribers[shift_id].discard(ws)

    async def broadcast(self, shift_id: str, message: dict[str, Any]) -> None:
        dead = []
        for ws in list(self._subscribers[shift_id]):
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(shift_id, ws)

    def count(self, shift_id: str) -> int:
        return len(self._subscribers[shift_id])


manager = ConnectionManager()
event_lock = asyncio.Lock()  # события одной системы применяются строго по очереди
