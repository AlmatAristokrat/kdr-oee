"""Точка входа FastAPI: uvicorn app.main:app --reload"""

import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from dataclasses import asdict

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app import __version__, bus, models
from app.api import analytics, events, health, imports, shifts, stops
from app.cli.migrate import upgrade_head
from app.config import get_settings
from app.db import SessionLocal, init_db
from app.events import EventError, manager
from app.importer import ImportSourceError, ImportValidationError, import_path
from app.oee import CATEGORIES
from app.queries import ConflictError, NotFoundError
from app.stop_service import classify_shift_keys

log = logging.getLogger(__name__)


def _auto_import() -> None:
    """Пилотный старт: если БД пустая и AUTO_IMPORT_ON_START=true — загрузить AUTO_IMPORT_PATH."""
    with SessionLocal() as session:
        if session.scalar(select(func.count()).select_from(models.Shift)):
            return
        try:
            result = import_path(session, settings.auto_import_path, restrict_to_data_dir=False)
            stats = classify_shift_keys(session, result.shift_keys)
            log.info(
                "Автоимпорт %s: смены %s, классифицировано остановок %d",
                result.source,
                ", ".join(result.shifts),
                stats.classified,
            )
        except (ImportSourceError, ImportValidationError) as exc:
            log.error("Автоимпорт %s не выполнен: %s", settings.auto_import_path, exc)


async def _relay_to_sockets(payload: dict) -> None:
    """Мост брокер → WebSocket: рассылаем то, что воркер положил в oee.stream."""
    shift_id = (payload.get("event") or {}).get("shift_id") or (payload.get("live") or {}).get("shift_id")
    if shift_id:
        await manager.broadcast(shift_id, payload)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if settings.auto_migrate:
        # Схема — из миграций: одинаково на SQLite и PostgreSQL (см. docs/adr/0001)
        upgrade_head()
    else:
        init_db()
    if settings.auto_import_on_start:
        _auto_import()

    # Режим брокера: каждый процесс API держит свою очередь и раздаёт события своим сокетам
    relay = asyncio.create_task(bus.relay_stream(_relay_to_sockets)) if bus.enabled() else None
    try:
        yield
    finally:
        if relay is not None:
            relay.cancel()
            with suppress(asyncio.CancelledError):
                await relay


settings = get_settings()

app = FastAPI(
    title="OEE ТПА — анализ смены",
    description="Почему станок не выполнил план: OEE термопластавтоматов и разбор остановок с помощью ИИ.",
    version=__version__,
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Единый формат ошибок: {"detail": "<по-русски>", "errors": [...]} ---------------------------


@app.exception_handler(ImportValidationError)
async def _import_validation_error(_request: Request, exc: ImportValidationError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc), "errors": [asdict(e) for e in exc.errors]})


@app.exception_handler(ImportSourceError)
async def _import_source_error(_request: Request, exc: ImportSourceError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})


@app.exception_handler(NotFoundError)
async def _not_found(_request: Request, exc: NotFoundError) -> JSONResponse:
    return JSONResponse(status_code=404, content={"detail": str(exc)})


@app.exception_handler(ConflictError)
async def _conflict(_request: Request, exc: ConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(EventError)
async def _event_error(_request: Request, exc: EventError) -> JSONResponse:
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.exception_handler(IntegrityError)
async def _integrity_error(request: Request, exc: IntegrityError) -> JSONResponse:
    """Конкурентная запись того же объекта (например, два импорта одной смены)."""
    log.warning("Нарушение целостности на %s: %s", request.url.path, exc)
    return JSONResponse(
        status_code=409,
        content={"detail": "Запись конфликтует с уже существующей в базе данных, обновите данные и повторите"},
    )


@app.exception_handler(OperationalError)
async def _operational_error(request: Request, exc: OperationalError) -> JSONResponse:
    """База занята или недоступна (SQLite: database is locked при живом потоке событий плюс импорт)."""
    log.warning("База данных недоступна на %s: %s", request.url.path, exc)
    return JSONResponse(status_code=503, content={"detail": "База данных недоступна, повторите запрос"})


@app.exception_handler(RequestValidationError)
async def _request_validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    raw = exc.errors()
    errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in raw]
    category_error = next((e for e in raw if e["loc"][-1:] == ("category",)), None)
    if category_error is not None:
        detail = f"Недопустимая категория «{category_error.get('input')}». Допустимые: {', '.join(CATEGORIES)}"
    else:
        detail = "Некорректный запрос: " + "; ".join(f"{'.'.join(map(str, e['loc']))} — {e['msg']}" for e in errors)
    return JSONResponse(status_code=422, content={"detail": detail, "errors": errors})


app.include_router(health.router, prefix="/api")
app.include_router(imports.router, prefix="/api")
app.include_router(shifts.router, prefix="/api")
app.include_router(stops.router, prefix="/api")
app.include_router(events.router, prefix="/api")
app.include_router(analytics.router, prefix="/api")
app.include_router(events.ws_router)
