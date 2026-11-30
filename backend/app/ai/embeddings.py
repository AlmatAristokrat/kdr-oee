"""Резервная классификация остановок по эмбеддингам, когда LLM недоступен.

Это не замена LLM: используется только как второй модельный fallback (после него — правила).
Текст остановки сравнивается с описаниями четырёх категорий по косинусной близости.
"""

import logging
import math

from app.ai.fallback_rules import assess, clarification_question
from app.ai.types import ClassificationResult, StopContext
from app.config import Settings

log = logging.getLogger(__name__)

PROTOTYPES: dict[str, str] = {
    "поломка": "поломка, неисправность оборудования или формы, авария, утечка, течь, "
               "падение давления в контуре, защита гидронасоса, отказ датчика, перегрев, гидравлика",
    "переналадка": "переналадка, смена формы или изделия, настройка режима, первый отлив, "
                   "замена оснастки, техническое обслуживание, пуск после ремонта",
    "ожидание сырья": "ожидание сырья, нет гранулы или материала, низкий уровень в бункере, "
                      "ждали подвоз материала, закончилась упаковка, нет транспорта",
    "иное": "иное, организационная причина, пересчёт тары, проверка ОТК, остановка с панели, "
            "автоматический цикл прерван, подробностей в журнале нет",
}

CATEGORY_HINTS: dict[str, str] = {
    "поломка": "неисправность оборудования или формы",
    "переналадка": "смена формы, настройка или ТО",
    "ожидание сырья": "нехватка материала или упаковки",
    "иное": "организационная причина",
}

_MIN_SCORE = 0.15
_MIN_MARGIN = 0.005
_PROTOTYPE_CACHE: dict[tuple[str, str], dict[str, list[float]]] = {}


def embeddings_available(settings: Settings) -> bool:
    return bool(
        settings.embeddings_base_url
        and settings.embeddings_api_key
        and settings.embeddings_model
    )


def _client(settings: Settings):  # noqa: ANN202 — тип клиента не нужен снаружи
    import openai

    return openai.OpenAI(
        base_url=settings.embeddings_base_url,
        api_key=settings.embeddings_api_key,
        timeout=settings.llm_timeout_s,
        max_retries=0,
    )


def _embed(client, model: str, texts: list[str]) -> list[list[float]]:  # noqa: ANN001
    response = client.embeddings.create(model=model, input=texts)
    return [item.embedding for item in response.data]


def _prototype_vectors(client, settings: Settings) -> dict[str, list[float]]:  # noqa: ANN001
    key = (settings.embeddings_base_url, settings.embeddings_model)
    if key not in _PROTOTYPE_CACHE:
        names = list(PROTOTYPES)
        vectors = _embed(client, settings.embeddings_model, [PROTOTYPES[name] for name in names])
        _PROTOTYPE_CACHE[key] = dict(zip(names, vectors, strict=True))
    return _PROTOTYPE_CACHE[key]


def _cosine(left: list[float], right: list[float]) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


def _stop_text(ctx: StopContext) -> str:
    parts = []
    if ctx.messages:
        parts.append("Сообщение станка: " + " ".join(message.text for message in ctx.messages))
    if ctx.note:
        parts.append("Заметка мастера: " + ctx.note.text)
    return ". ".join(parts) or "Остановка без записей"


def classify_by_embeddings(
    ctx: StopContext, settings: Settings
) -> ClassificationResult | None:
    """Вернуть результат или None, если эмбеддинги недоступны/неуверены."""
    if not embeddings_available(settings):
        return None
    try:
        client = _client(settings)
        prototypes = _prototype_vectors(client, settings)
        [vector] = _embed(client, settings.embeddings_model, [_stop_text(ctx)])
    except Exception as exc:  # noqa: BLE001 — сеть/ключ: спокойно уходим в правила
        log.warning("Эмбеддинги недоступны для %s: %s — используются правила", ctx.record_id, exc)
        return None

    ranked = sorted(
        ((name, _cosine(vector, prototype)) for name, prototype in prototypes.items()),
        key=lambda item: item[1],
        reverse=True,
    )
    (category, score), (_, second_score) = ranked[0], ranked[1]
    margin = score - second_score
    if score < _MIN_SCORE or margin < _MIN_MARGIN:
        return None

    confidence = min(0.8, max(0.45, 0.45 + margin * 3))
    assessment = assess(ctx)
    needs_clarification = (
        assessment.missing_record
        or assessment.conflict
        or (assessment.note is not None and assessment.note.uninformative)
    )
    question = clarification_question(ctx, assessment, category) if needs_clarification else None
    if needs_clarification:
        confidence = min(confidence, 0.6)

    evidence = ctx.record_ids
    explanation = (
        f"Записи {', '.join(evidence) or 'без записей'} ближе всего к категории "
        f"«{category}»: {CATEGORY_HINTS[category]}. Классификация по эмбеддингам."
    )
    return ClassificationResult(
        category=category,
        confidence=confidence,
        explanation=explanation,
        evidence_ids=evidence,
        needs_clarification=needs_clarification,
        clarification_question=question,
        source="embeddings",
        model=settings.embeddings_model,
    )
