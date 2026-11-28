"""Pydantic-схемы API. Категории остановок фиксированы кейсом."""

from typing import Literal, get_args

StopCategory = Literal["поломка", "переналадка", "ожидание сырья", "иное"]
CATEGORIES: tuple[str, ...] = get_args(StopCategory)

# Остальные схемы запросов/ответов — по контракту API.md (этапы 1–4).
