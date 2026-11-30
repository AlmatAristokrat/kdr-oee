"""Живой режим: POST /api/events, WebSocket /ws/shifts/{shift_id}, сброс фактов смены."""

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Query, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import models
from app.db import SessionLocal, get_session
from app.events import EventIn, apply_event, event_lock, latest_time, live_metrics, manager
from app.queries import NotFoundError, get_shift
from app.schemas import ErrorResponse, EventResponse, LiveMetrics, ResetResponse
from app.stop_service import classify_shifts

log = logging.getLogger(__name__)
router = APIRouter(tags=["живой режим"])
ws_router = APIRouter()


def _classify_in_background(machine_id: str, shift_id: str) -> None:
    """После закрытия STOP или новой заметки — классифицировать изменившиеся остановки (кеш по хешу)."""
    try:
        with SessionLocal() as session:
            shift = session.get(models.Shift, (machine_id, shift_id))
            if shift is not None:
                classify_shifts(session, [shift])
    except Exception:
        log.exception("Фоновая классификация %s/%s не удалась", machine_id, shift_id)


def _apply(session: Session, event: EventIn) -> tuple[bool, LiveMetrics]:
    changed = apply_event(session, event)
    shift = get_shift(session, event.shift_id, event.machine_id)
    return changed, LiveMetrics.model_validate(live_metrics(session, shift, event.time))


@router.post(
    "/events",
    operation_id="postEvent",
    summary="Принять событие от эмулятора / системы сбора данных",
    description="Идемпотентно: повтор события с тем же record_id, состоянием и началом — 200 без изменений. "
    "Событие старше последней смены состояния — 409, некорректный payload — 422.",
    response_model=EventResponse,
    responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
async def post_event(
    event: EventIn, background: BackgroundTasks, session: Session = Depends(get_session)
) -> EventResponse:
    async with event_lock:
        changed, live = await run_in_threadpool(_apply, session, event)
    if changed:
        background.add_task(_classify_in_background, event.machine_id, event.shift_id)
    else:
        log.debug("Событие %s/%s не изменило данные (повтор или не влияет на остановки)", event.shift_id, event.type)
    await manager.broadcast(
        event.shift_id,
        {
            "type": "event",
            "event": event.model_dump(mode="json"),
            "live": live.model_dump(mode="json"),
        },
    )
    return EventResponse(accepted=True, live=live)


@router.post(
    "/shifts/{shift_id}/reset",
    operation_id="resetShift",
    summary="Очистить факты смены (перед прогоном эмулятора)",
    description="Удаляет states, cycles, messages, notes, quality, классификации и решения мастера. "
    "Сменное задание и перерывы остаются.",
    response_model=ResetResponse,
    responses={404: {"model": ErrorResponse}},
)
def reset_shift(
    shift_id: str, machine_id: str | None = Query(default=None), session: Session = Depends(get_session)
) -> ResetResponse:
    shift = get_shift(session, shift_id, machine_id)
    deleted: dict[str, int] = {}
    stop_ids = list(
        session.scalars(
            select(models.StateInterval.record_id).where(
                models.StateInterval.machine_id == shift.machine_id, models.StateInterval.shift_id == shift.shift_id
            )
        )
    )
    for name, model in (
        ("stop_classifications", models.StopClassification),
        ("master_decisions", models.MasterDecision),
    ):
        deleted[name] = session.execute(delete(model).where(model.stop_record_id.in_(stop_ids))).rowcount
    for name, model in (
        ("states", models.StateInterval),
        ("cycles", models.Cycle),
        ("messages", models.MachineMessage),
        ("notes", models.MasterNote),
        ("quality", models.QualityReport),
    ):
        deleted[name] = session.execute(
            delete(model).where(model.machine_id == shift.machine_id, model.shift_id == shift.shift_id)
        ).rowcount
    session.commit()
    return ResetResponse(shift_id=shift.shift_id, deleted=deleted)


@ws_router.websocket("/ws/shifts/{shift_id}")
async def shift_stream(ws: WebSocket, shift_id: str) -> None:
    with SessionLocal() as session:
        try:
            shift = get_shift(session, shift_id)
        except NotFoundError as exc:
            await ws.close(code=4404, reason=str(exc))
            return
        snapshot = LiveMetrics.model_validate(live_metrics(session, shift, latest_time(session, shift)))
    await manager.connect(shift_id, ws)
    try:
        await ws.send_json({"type": "snapshot", "live": snapshot.model_dump(mode="json")})
        while True:
            await ws.receive_text()  # входящие сообщения не нужны — держим соединение
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(shift_id, ws)
