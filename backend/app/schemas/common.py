"""Общие листья схем: категория, тип времени завода, конверт ошибки, счётчики.

Здесь нет зависимостей от других модулей схем — пакет `app.schemas` строится снизу вверх:
`common` → `shifts`/`analytics` → `stops`. Так у `stops` может быть `ShiftReasons`, а у `shifts` —
ничего из `stops`.
"""

from datetime import datetime
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, PlainSerializer

from app.config import to_plant_time
from app.oee import CATEGORIES

StopCategory = Literal["поломка", "переналадка", "ожидание сырья", "иное"]
assert get_args(StopCategory) == CATEGORIES, "категории в schemas и oee должны совпадать"

# Все времена в ответах — ISO 8601 в часовом поясе завода: 2026-11-01T09:40:00+05:00
PlantDatetime = Annotated[
    datetime,
    PlainSerializer(lambda v: to_plant_time(v).isoformat(), return_type=str, when_used="json"),
]


def pct(value: float | None) -> float | None:
    """Доля → проценты с 4 знаками. Округление только здесь, при выводе."""
    return None if value is None else round(value * 100, 4)


class ErrorResponse(BaseModel):
    """Единый конверт ошибки для всех ручек."""

    detail: str
    errors: list[dict] | None = None


class MessageOut(BaseModel):
    """Сообщение контроллера станка — используется и в таймлайне, и в карточке остановки."""

    record_id: str
    time: PlantDatetime
    text: str


class NoteOut(BaseModel):
    """Заметка мастера — используется и в таймлайне, и в карточке остановки."""

    record_id: str
    start: PlantDatetime
    end: PlantDatetime
    text: str
