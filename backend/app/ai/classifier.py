"""Классификатор остановок: LLM (anthropic | openai | ollama) с проверкой ответа и fallback на правила.

Порядок:
1. LLM_PROVIDER=none или нет ключа/модели — сразу правила.
2. Вызов LLM с таймаутом. Ответ валидируется Pydantic и нашими проверками
   (категория из списка, ссылки на record_id, evidence только из переданных записей).
3. Невалидный ответ — один повтор; снова невалидный, сетевая ошибка, таймаут, отказ — сначала
   эмбеддинги (если настроены), затем правила.
Флаг needs_clarification дополнительно проверяется правилами: если записи нет, заметка
неинформативна или записи противоречат друг другу — уточнение требуется всегда.
"""

import logging
from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, ValidationError

from app.ai.embeddings import classify_by_embeddings, embeddings_available
from app.ai.fallback_rules import assess, clarification_question, classify_by_rules
from app.ai.prompts import SYSTEM_PROMPT, build_user_prompt
from app.ai.types import ClassificationResult, StopContext
from app.config import Settings, get_settings

log = logging.getLogger(__name__)

DEFAULT_MODELS = {"anthropic": "claude-opus-5-5"}
MAX_ATTEMPTS = 2  # первая попытка + один повтор при невалидном ответе
_LOW_CONFIDENCE = 0.6
# Потолок, когда вердикт опирается только на заметку мастера (сообщение станка нейтрально)
_ONE_SOURCE_CONFIDENCE = 0.9


class LlmAnswer(BaseModel):
    """Схема ответа модели. Только типы — диапазоны проверяет _validate (не все провайдеры их поддерживают)."""

    category: Literal["поломка", "переналадка", "ожидание сырья", "иное"]
    confidence: float
    explanation: str
    evidence_ids: list[str]
    needs_clarification: bool
    clarification_question: str | None = None


class InvalidAnswer(Exception):
    """Ответ модели не прошёл проверку — повод для повтора."""


LlmCall = Callable[[str, str], str]  # (system, user) -> JSON-текст ответа


def model_name(settings: Settings) -> str:
    return settings.llm_model or DEFAULT_MODELS.get(settings.llm_provider, "")


def llm_available(settings: Settings) -> bool:
    if settings.llm_provider == "none" or not model_name(settings):
        return False
    if settings.llm_provider == "anthropic":
        return True  # ключ может прийти из ANTHROPIC_API_KEY или профиля `ant auth login`
    if settings.llm_provider == "openai":
        return bool(settings.openai_api_key)
    return True  # ollama — локально, ключ не нужен


def _anthropic_call(settings: Settings) -> LlmCall:
    import anthropic

    client = anthropic.Anthropic(
        api_key=settings.anthropic_api_key or None, timeout=settings.llm_timeout_s, max_retries=1
    )

    def call(system: str, user: str) -> str:
        response = client.messages.parse(
            model=model_name(settings),
            max_tokens=4000,
            system=system,
            messages=[{"role": "user", "content": user}],
            output_format=LlmAnswer,
            output_config={"effort": "low"},  # короткая классификация — низкого усилия достаточно
        )
        if response.stop_reason == "refusal" or response.parsed_output is None:
            raise InvalidAnswer(f"модель не вернула ответ (stop_reason={response.stop_reason})")
        return response.parsed_output.model_dump_json()

    return call


def _openai_compatible_call(settings: Settings) -> LlmCall:
    import openai

    if settings.llm_provider == "ollama":
        client = openai.OpenAI(
            base_url=settings.ollama_base_url, api_key="ollama", timeout=settings.llm_timeout_s, max_retries=1
        )
    else:
        client = openai.OpenAI(
            base_url=settings.openai_base_url,
            api_key=settings.openai_api_key,
            timeout=settings.llm_timeout_s,
            max_retries=1,
        )

    def call(system: str, user: str) -> str:
        response = client.chat.completions.create(
            model=model_name(settings),
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
        )
        return response.choices[0].message.content or ""

    return call


def make_llm_call(settings: Settings) -> LlmCall:
    if settings.llm_provider == "anthropic":
        return _anthropic_call(settings)
    return _openai_compatible_call(settings)


def _validate(raw: str, ctx: StopContext) -> LlmAnswer:
    try:
        answer = LlmAnswer.model_validate_json(raw)
    except ValidationError as exc:
        raise InvalidAnswer(f"ответ не соответствует схеме: {exc.errors()[:2]}") from exc

    if not 0 <= answer.confidence <= 1:
        raise InvalidAnswer(f"confidence вне диапазона 0…1: {answer.confidence}")
    if not 10 <= len(answer.explanation) <= 600:
        raise InvalidAnswer("объяснение пустое или слишком длинное")
    unknown = [rid for rid in answer.evidence_ids if rid not in ctx.record_ids]
    if unknown:
        raise InvalidAnswer(f"evidence_ids содержит несуществующие записи: {unknown}")
    # Объяснение обязано ссылаться на обе исходные записи: первое сообщение станка и заметку
    required = ([ctx.messages[0].record_id] if ctx.messages else []) + ([ctx.note.record_id] if ctx.note else [])
    missing = [rid for rid in required if rid not in answer.explanation]
    if missing:
        raise InvalidAnswer(f"объяснение не ссылается на записи: {missing}")
    return answer


def _finalize(answer: LlmAnswer, ctx: StopContext, model: str) -> ClassificationResult:
    """Ответ модели + детерминированная проверка флага уточнения."""
    a = assess(ctx)
    needs = (
        answer.needs_clarification or a.missing_record or a.conflict or (a.note is not None and a.note.uninformative)
    )
    question = answer.clarification_question if needs else None
    if needs and not question:
        question = clarification_question(ctx, a, answer.category)
    confidence = min(answer.confidence, _LOW_CONFIDENCE) if needs else answer.confidence
    if not needs and (a.message is None or a.message.category is None):
        # Вывод держится только на одной записи (сообщение станка ничего не говорит):
        # модель в таких случаях склонна заявлять 100 %, а опоры на втором источнике нет.
        confidence = min(confidence, _ONE_SOURCE_CONFIDENCE)
    evidence = answer.evidence_ids or ctx.record_ids
    return ClassificationResult(
        category=answer.category,
        confidence=confidence,
        explanation=answer.explanation.strip(),
        evidence_ids=evidence,
        needs_clarification=needs,
        clarification_question=question,
        source="llm",
        model=model,
    )


def _fallback(ctx: StopContext, settings: Settings) -> ClassificationResult:
    """LLM недоступен: сначала эмбеддинги (если настроены), затем детерминированные правила."""
    if settings.llm_provider == "openai" and embeddings_available(settings):
        result = classify_by_embeddings(ctx, settings)
        if result is not None:
            return result
    return classify_by_rules(ctx)


def classify_stop(
    ctx: StopContext,
    settings: Settings | None = None,
    llm_call: LlmCall | None = None,
) -> ClassificationResult:
    """Классифицировать одну остановку. llm_call можно подменить в тестах."""
    settings = settings or get_settings()
    if llm_call is None:
        if not llm_available(settings):
            return _fallback(ctx, settings)
        try:
            llm_call = make_llm_call(settings)
        except Exception:
            log.exception("Не удалось создать клиента LLM, используется резервный классификатор")
            return _fallback(ctx, settings)

    user_prompt = build_user_prompt(ctx)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            answer = _validate(llm_call(SYSTEM_PROMPT, user_prompt), ctx)
            return _finalize(answer, ctx, model_name(settings) or "custom")
        except InvalidAnswer as exc:
            log.warning("LLM: невалидный ответ по %s (попытка %d): %s", ctx.record_id, attempt, exc)
        except Exception as exc:
            log.warning("LLM недоступен для %s: %s — резервный классификатор", ctx.record_id, exc)
            break
    return _fallback(ctx, settings)
