"""Живой режим: приём событий, WebSocket, сброс смены, прогон эмулятора."""

import logging
import subprocess
import threading

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import bus, models
from app.config import get_settings
from app.db import SessionLocal
from app.dependencies import SessionDep, require_api_key
from app.emulator import spawn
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


def _snapshot(session: Session, event: EventIn) -> LiveMetrics:
    """Снимок без применения события — ответ в режиме брокера, где применяет воркер."""
    shift = get_shift(session, event.shift_id, event.machine_id)
    return LiveMetrics.model_validate(live_metrics(session, shift, latest_time(session, shift)))


_simulation_lock = threading.Lock()
_simulation: subprocess.Popen | None = None


@router.post(
    "/events",
    operation_id="postEvent",
    summary="Принять событие от эмулятора / системы сбора данных",
    description="Идемпотентно: повтор события с тем же record_id, состоянием и началом — 200 без изменений. "
    "Событие старше последней смены состояния — 409, некорректный payload — 422.",
    response_model=EventResponse,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    # Пишущий эндпоинт: при заданном API_KEY нужен заголовок X-API-Key
    dependencies=[Depends(require_api_key)],
)
async def post_event(event: EventIn, background: BackgroundTasks, session: SessionDep) -> EventResponse:
    # С брокером событие применяет воркер, а не этот процесс (docs/adr/0004).
    # Живые показатели в ответе — последний известный снимок; актуальные придут по WebSocket.
    if bus.enabled():
        await bus.publish_event(event.model_dump(mode="json"))
        live = await run_in_threadpool(_snapshot, session, event)
        return EventResponse(accepted=True, live=live)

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
    "/simulate",
    operation_id="startSimulation",
    summary="Прогнать смену эмулятором",
    description="Запускает эмулятор ТПА на сервере: события идут тем же путём, что и у шлюза сбора "
    "данных. Нужен, чтобы показывать живые события без терминала.",
    responses={401: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
    dependencies=[Depends(require_api_key)],
)
def start_simulation(
    request: Request,
    shift_id: str = Query(default="S01", description="Смена из data/seed"),
    speed: float = Query(default=600, gt=0, description="Ускорение времени"),
) -> dict:
    global _simulation
    # В контейнере внешний адрес не равен внутреннему: compose задаёт SIMULATION_URL
    base_url = get_settings().simulation_url.rstrip("/") or str(request.base_url).rstrip("/")
    with _simulation_lock:
        if _simulation is not None and _simulation.poll() is None:
            raise HTTPException(409, "Эмулятор уже запущен")
        # Ключ передаём дочернему процессу, иначе эмулятор получит 401 на пишущих эндпоинтах
        _simulation = spawn(shift_id, base_url, speed, api_key=get_settings().api_key)
    return {"started": True, "shift_id": shift_id, "speed": speed, "url": base_url}


@router.get("/simulate", operation_id="getSimulationStatus", summary="Идёт ли прогон эмулятора")
def simulation_status() -> dict:
    running = _simulation is not None and _simulation.poll() is None
    if running:
        return {"running": True, "exit_code": None}
    return {"running": False, "exit_code": _simulation.returncode if _simulation else None}


@router.post(
    "/shifts/{shift_id}/reset",
    operation_id="resetShift",
    summary="Очистить факты смены (перед прогоном эмулятора)",
    description="Удаляет states, cycles, messages, quality, импортированные заметки, заметки из событий "
    "и кеш классификаций. Заметки, написанные мастером на экране (source=screen), сменное задание, "
    "перерывы и решения мастера остаются: прогон пересоздаёт те же record_id, и данные "
    "привязываются к остановкам снова.",
    response_model=ResetResponse,
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    dependencies=[Depends(require_api_key)],
)
def reset_shift(session: SessionDep, shift_id: str, machine_id: str | None = Query(default=None)) -> ResetResponse:
    """Очистить факты смены: states, cycles, messages, quality, импортированные заметки и кеш классификаций.

    Решения мастера и заметки, написанные им на экране (source=screen), не удаляются. Это человеческий
    факт, а не производная журнала: прогон смены пересоздаёт те же `record_id`, поэтому решение,
    заметка и их автор снова видны в карточке остановки.
    """
    shift = get_shift(session, shift_id, machine_id)
    deleted: dict[str, int] = {}
    stop_ids = list(
        session.scalars(
            select(models.StateInterval.record_id).where(
                models.StateInterval.machine_id == shift.machine_id, models.StateInterval.shift_id == shift.shift_id
            )
        )
    )
    # Кеш классификаций умирает вместе с фактами: он выведен из них и адресован по input_hash (ADR 0003)
    deleted["stop_classifications"] = session.execute(
        delete(models.StopClassification).where(models.StopClassification.stop_record_id.in_(stop_ids))
    ).rowcount
    for name, model in (
        ("states", models.StateInterval),
        ("cycles", models.Cycle),
        ("messages", models.MachineMessage),
        ("notes", models.MasterNote),
        ("quality", models.QualityReport),
    ):
        stmt = delete(model).where(model.machine_id == shift.machine_id, model.shift_id == shift.shift_id)
        if model is models.MasterNote:
            # Заметка мастера с экрана — человеческий ввод, прогон её не стирает (ADR 0009)
            stmt = stmt.where(models.MasterNote.source != "screen")
        deleted[name] = session.execute(stmt).rowcount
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
