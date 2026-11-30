"""Классификация остановок: публичная поверхность подсистемы.

Снаружи нужны три вещи: классифицировать остановку, получить типы результата и узнать,
готов ли провайдер. Провайдеры — правила, эмбеддинги, LLM — детали реализации: их выбор
задаётся настройками, а не импортом. Поэтому `from app.ai import ...` разрешён,
а `from app.ai.classifier import ...` в других модулях — уже нет (см. tests/test_layering.py).
"""

from app.ai.classifier import classify_stop, llm_available, model_name
from app.ai.embeddings import embeddings_available
from app.ai.types import ClassificationResult, StopContext

__all__ = [
    "ClassificationResult",
    "StopContext",
    "classify_stop",
    "embeddings_available",
    "llm_available",
    "model_name",
]
