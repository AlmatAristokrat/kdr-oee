"""Pydantic-схемы API. Категории остановок фиксированы кейсом."""

from datetime import datetime
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, Field, PlainSerializer

from app.config import to_plant_time

StopCategory = Literal["поломка", "переналадка", "ожидание сырья", "иное"]
CATEGORIES: tuple[str, ...] = get_args(StopCategory)

# Все времена в ответах — ISO 8601 в часовом поясе завода: 2026-11-01T09:40:00+05:00
PlantDatetime = Annotated[
    datetime,
    PlainSerializer(lambda v: to_plant_time(v).isoformat(), return_type=str, when_used="json"),
]


class ErrorResponse(BaseModel):
    detail: str
    errors: list[dict] | None = None


# --- Импорт -------------------------------------------------------------------------------------


class ImportPathRequest(BaseModel):
    path: str = Field(description="Каталог с CSV относительно корня проекта, внутри DATA_DIR",
                      examples=["data/basic/S01"])


class ImportIssueOut(BaseModel):
    code: str
    message: str
    file: str | None = None
    row: int | None = None
    machine_id: str | None = None
    shift_id: str | None = None


class TableStatsOut(BaseModel):
    rows: int
    inserted: int
    updated: int


class ImportResponse(BaseModel):
    source: str
    shifts: list[str]
    files: dict[str, TableStatsOut]
    warnings: list[ImportIssueOut]
