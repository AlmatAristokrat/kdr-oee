"""Служебные эндпоинты: живость (liveness), готовность (readiness) и сводка для человека.

`/api/live` — процесс жив, БД не трогаем. `/api/ready` — можно пускать трафик: БД отвечает и схема
на голове миграций, иначе 503 (compose-healthcheck гейтит старт фронтенда по готовности).
`/api/health` — сводка для экрана и жюри: форма ответа не менялась, 200 даже при проблемах.
"""

import logging

from fastapi import APIRouter, Response
from sqlalchemy import text

from app import __version__
from app.ai import embeddings_available, llm_available, model_name
from app.cli.migrate import current_revision, head_revision
from app.config import get_settings
from app.db import engine

log = logging.getLogger(__name__)

router = APIRouter(tags=["служебное"])


def _db_error() -> str | None:
    """Дешёвая проверка соединения (`SELECT 1`). Возвращает класс ошибки или None."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        return exc.__class__.__name__
    return None


@router.get("/live", operation_id="getLive", summary="Живость процесса (без обращения к БД)")
def live() -> dict:
    """200, пока процесс отвечает. БД и LLM не проверяются — это задача `/api/ready`."""
    return {"status": "ok", "version": __version__}


@router.get(
    "/ready",
    operation_id="getReady",
    summary="Готовность: БД отвечает, миграции на head",
    description="200 — можно пускать трафик. 503 — БД недоступна или схема не доведена до head. "
    "Недоступность LLM — деградация, а не недоступность: работают правила, ответ остаётся 200.",
    responses={503: {"description": "БД недоступна или миграции не на head"}},
)
def ready(response: Response) -> dict:
    settings = get_settings()
    db_error = _db_error()

    revision: str | None = None
    head: str | None = None
    if db_error is None:
        try:
            revision = current_revision(engine)
            head = head_revision()
        except Exception as exc:  # каталог миграций недоступен, БД отвалилась между вызовами
            log.warning("Готовность: не удалось прочитать ревизию миграций: %s", exc)
            db_error = exc.__class__.__name__

    migrations_ok = revision is not None and revision == head
    if db_error is not None or not migrations_ok:
        response.status_code = 503
        return {
            "status": "unavailable",
            "version": __version__,
            "db": db_error or "ok",
            "migrations": revision,
            "migrations_head": head,
        }

    return {
        "status": "ok",
        "version": __version__,
        "db": "ok",
        "migrations": revision,
        "migrations_head": head,
        # LLM может быть недоступен — тогда классифицируют правила: это не повод не пускать трафик
        "llm_provider": settings.llm_provider,
        "llm_ready": llm_available(settings),
        "embeddings_ready": embeddings_available(settings),
    }


@router.get("/health", operation_id="getHealth", summary="Проверка работоспособности")
def health() -> dict:
    """Сводка для человека и фронтенда: всегда 200, проблемы видны в полях `status` и `db`."""
    settings = get_settings()
    db_error = _db_error()
    db_status = "ok" if db_error is None else f"error: {db_error}"
    return {
        "status": "ok" if db_status == "ok" else "degraded",
        "version": __version__,
        "db": db_status,
        "llm_provider": settings.llm_provider,
        "llm_model": model_name(settings) or None,
        # false — остановки классифицируются правилами (ai.source = "rules")
        "llm_ready": llm_available(settings),
        "embeddings_model": settings.embeddings_model or None,
        # true — при недоступности LLM сработает семантический fallback (ai.source = "embeddings")
        "embeddings_ready": embeddings_available(settings),
    }
