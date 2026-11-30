"""Остановки: карточка, перезапуск ИИ, решение мастера."""

from fastapi import APIRouter, Query
from fastapi.concurrency import run_in_threadpool

from app import models
from app.api.shifts import shift_reasons
from app.dependencies import SessionDep
from app.queries import get_stop
from app.schemas import DecisionRequest, DecisionResponse, ErrorResponse, StopCard
from app.stop_service import build_card, classify_contexts, save_decision, stop_context

router = APIRouter(tags=["остановки"])


@router.get(
    "/stops/{record_id}",
    operation_id="getStop",
    summary="Карточка остановки",
    response_model=StopCard,
    responses={404: {"model": ErrorResponse}},
)
def get_stop_card(session: SessionDep, record_id: str) -> StopCard:
    return build_card(session, get_stop(session, record_id))


@router.post(
    "/stops/{record_id}/classify",
    operation_id="classifyStop",
    summary="Классифицировать / переклассифицировать остановку",
    description="Без force возвращает кеш, если он актуален. С force=true всегда вызывает модель заново.",
    response_model=StopCard,
    responses={404: {"model": ErrorResponse}},
)
async def classify(
    session: SessionDep,
    record_id: str,
    force: bool = Query(default=False, description="Вызвать модель заново, даже если результат уже есть"),
) -> StopCard:
    stop = get_stop(session, record_id)
    await run_in_threadpool(classify_contexts, session, [stop_context(session, stop)], force)
    return build_card(session, stop)


@router.post(
    "/stops/{record_id}/decision",
    operation_id="decideStop",
    summary="Решение мастера по категории",
    description="Сохраняет новое решение (история не перезаписывается) и возвращает пересчитанные "
    "минуты по причинам. Простой и OEE от категории не зависят.",
    response_model=DecisionResponse,
    responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
)
def decide(session: SessionDep, record_id: str, body: DecisionRequest) -> DecisionResponse:
    stop = get_stop(session, record_id)
    save_decision(session, stop, body)
    shift = session.get(models.Shift, (stop.machine_id, stop.shift_id))
    return DecisionResponse(stop=build_card(session, stop), shift=shift_reasons(session, shift))
