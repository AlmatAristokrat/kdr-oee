"""Схемы импорта CSV: запрос по пути, наборы на диске, отчёт и предупреждения."""

from pydantic import BaseModel, Field


class ImportPathRequest(BaseModel):
    path: str = Field(
        description="Каталог с CSV относительно корня проекта, внутри DATA_DIR", examples=["data/seed/S01"]
    )


class ImportSourceOut(BaseModel):
    """Набор CSV, доступный для загрузки без ручного ввода пути."""

    path: str = Field(description="Каталог относительно корня проекта", examples=["data/seed/S01"])
    shift_ids: list[str] = Field(description="Смены в наборе", examples=[["S01"]])
    machine_ids: list[str] = Field(description="Станки в наборе", examples=[["TPA-01"]])
    has_cycles: bool = Field(description="Есть ли cycles.csv (детализация по циклам)")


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


class ClassificationStatsOut(BaseModel):
    stops_total: int
    classified: int
    cached: int
    by_source: dict[str, int]


class ImportResponse(BaseModel):
    source: str
    shifts: list[str]
    files: dict[str, TableStatsOut]
    classification: ClassificationStatsOut | None
    warnings: list[ImportIssueOut]
