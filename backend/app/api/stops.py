"""Остановки: карточка, перезапуск ИИ, решение мастера."""

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool

from app import models
from app.api.shifts import shift_reasons
from app.dependencies import ApiKeyDep, SessionDep, require_api_key, resolve_author
from app.queries import get_stop
from app.schemas import DecisionRequest, DecisionResponse, ErrorResponse, StopCard
from app.schemas.stops import NoteRequest
from app.stop_service import (
    add_stop_note,
    build_card,
    classify_contexts,
    save_decision,
    stop_context,
)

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
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    # Переклассификация зовёт модель (деньги и время) — пишущий эндпоинт
    dependencies=[Depends(require_api_key)],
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
    responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}},
    dependencies=[Depends(require_api_key)],
)
def decide(session: SessionDep, record_id: str, body: DecisionRequest, author: ApiKeyDep) -> DecisionResponse:
    stop = get_stop(session, record_id)
    # Ключ настроен — метка ключа показывает, откуда пришла запись (с какого рабочего места).
    # Имя мастера — свободный текст: оно принимается на доверии и лишь сохраняется рядом с меткой
    body = body.model_copy(update={"author": resolve_author(body.author, author)})
    save_decision(session, stop, body)
    shift = session.get(models.Shift, (stop.machine_id, stop.shift_id))
    return DecisionResponse(stop=build_card(session, stop), shift=shift_reasons(session, shift))


@router.post(
    "/stops/{record_id}/note",
    operation_id="addStopNote",
    summary="Добавить заметку мастера к остановке",
    description="Мастер пишет объяснение на экране — оно ложится в ту же таблицу, что и импортированные "
    "заметки, и становится доказательством для ИИ. Заметка покрывает интервал остановки, поэтому "
    "переклассификация идёт без force: меняется input_hash. Возвращается свежая карточка.",
    response_model=StopCard,
    responses={
        401: {"model": ErrorResponse},
        404: {"model": ErrorResponse},
        409: {"model": ErrorResponse},
        422: {"model": ErrorResponse},
    },
    dependencies=[Depends(require_api_key)],
)
async def add_note(session: SessionDep, record_id: str, body: NoteRequest, author: ApiKeyDep) -> StopCard:
    stop = get_stop(session, record_id)
    # Та же логика, что и в решении: имя из формы сохраняется, метка ключа показывает, откуда
    # пришла запись. Имя — свободный текст и принимается на доверии
    body = body.model_copy(update={"author": resolve_author(body.author, author)})
    await run_in_threadpool(add_stop_note, session, stop, body)
    await run_in_threadpool(classify_contexts, session, [stop_context(session, stop)])
    return build_card(session, stop)
