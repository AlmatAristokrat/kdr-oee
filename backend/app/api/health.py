from fastapi import APIRouter
from sqlalchemy import text

from app import __version__
from app.ai.classifier import llm_available, model_name
from app.ai.embeddings import embeddings_available
from app.config import get_settings
from app.db import engine

router = APIRouter(tags=["служебное"])


@router.get("/health", summary="Проверка работоспособности")
def health() -> dict:
    settings = get_settings()
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception as exc:  # noqa: BLE001 — health должен ответить в любом случае
        db_status = f"error: {exc.__class__.__name__}"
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
