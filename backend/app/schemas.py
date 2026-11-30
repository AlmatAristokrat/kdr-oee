"""Pydantic-схемы API. Категории остановок фиксированы кейсом."""

from datetime import datetime
from typing import Annotated, Literal, get_args

from pydantic import BaseModel, Field, PlainSerializer

from app.config import to_plant_time
from app.oee import CATEGORIES

StopCategory = Literal["поломка", "переналадка", "ожидание сырья", "иное"]
assert get_args(StopCategory) == CATEGORIES, "категории в schemas и oee должны совпадать"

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


# --- Смены --------------------------------------------------------------------------------------


def pct(value: float | None) -> float | None:
    """Доля → проценты с 2 знаками. Округление только здесь, при выводе."""
    return None if value is None else round(value * 100, 2)


class ShiftListItem(BaseModel):
    machine_id: str
    shift_id: str
    product: str
    start: PlantDatetime
    end: PlantDatetime
    oee: float | None
    oee_pct: float | None
    data_complete: bool
    coverage_pct: float


class InputValue(BaseModel):
    value: float | int | None
    unit: str
    label: str


class ShiftSummary(BaseModel):
    machine_id: str
    shift_id: str
    product: str
    start: PlantDatetime
    end: PlantDatetime

    target_good: int
    good: int | None
    produced: int | None
    rejected: int | None
    shortfall: int | None
    theoretical_max: float
    quality_scope: str | None

    shift_duration_min: float
    break_min: float
    planned_min: float
    observed_planned_min: float
    downtime_min: float
    run_min: float

    availability: float | None
    performance: float | None
    quality: float | None
    oee: float | None
    availability_pct: float | None
    performance_pct: float | None
    quality_pct: float | None
    oee_pct: float | None

    stops_count: int
    minutes_by_reason: dict[str, float]
    unclassified_min: float

    coverage_pct: float
    no_signal_min: float
    data_complete: bool

    cycles_produced: int | None
    cycles_match_quality: bool | None

    inputs: dict[str, InputValue]
    calculation: list[str]


class TimelineInterval(BaseModel):
    record_id: str
    state: str
    start: PlantDatetime
    end: PlantDatetime | None
    duration_min: float | None


class MessageOut(BaseModel):
    record_id: str
    time: PlantDatetime
    text: str


class NoteOut(BaseModel):
    record_id: str
    start: PlantDatetime
    end: PlantDatetime
    text: str


class Timeline(BaseModel):
    machine_id: str
    shift_id: str
    start: PlantDatetime
    end: PlantDatetime
    intervals: list[TimelineInterval]
    messages: list[MessageOut]
    notes: list[NoteOut]


# --- Остановки ----------------------------------------------------------------------------------


class StopListItem(BaseModel):
    record_id: str
    start: PlantDatetime
    end: PlantDatetime | None
    duration_min: float
    ai_category: StopCategory | None
    final_category: StopCategory | None
    decided_by_master: bool
    needs_clarification: bool


class MatchedNoteOut(NoteOut):
    overlap_min: float


class AiResultOut(BaseModel):
    category: StopCategory
    confidence: float
    explanation: str
    evidence_ids: list[str]
    needs_clarification: bool
    clarification_question: str | None
    source: Literal["llm", "embeddings", "rules"]
    model: str | None
    classified_at: PlantDatetime


class MasterDecisionOut(BaseModel):
    category: StopCategory
    comment: str | None
    author: str
    decided_at: PlantDatetime


class StopCard(BaseModel):
    record_id: str
    machine_id: str
    shift_id: str
    start: PlantDatetime
    end: PlantDatetime | None
    duration_s: float
    duration_min: float
    machine_message: MessageOut | None
    extra_messages: list[MessageOut]
    master_note: MatchedNoteOut | None
    ai: AiResultOut | None
    master_decision: MasterDecisionOut | None
    decision_history: list[MasterDecisionOut]
    final_category: StopCategory | None
    categories: list[str] = Field(default_factory=lambda: list(CATEGORIES))


class DecisionRequest(BaseModel):
    category: StopCategory
    comment: str | None = Field(default=None, max_length=2000)
    author: str = Field(default="мастер", min_length=1, max_length=128)


class ShiftReasons(BaseModel):
    shift_id: str
    downtime_min: float
    oee: float | None
    oee_pct: float | None
    minutes_by_reason: dict[str, float]
    unclassified_min: float


class DecisionResponse(BaseModel):
    stop: StopCard
    shift: ShiftReasons


# --- Живые события ------------------------------------------------------------------------------


class LiveMetrics(BaseModel):
    machine_id: str
    shift_id: str
    as_of: PlantDatetime
    current_state: str | None
    current_record_id: str | None
    current_state_since: PlantDatetime | None
    produced: int
    cycles_count: int
    downtime_min: float
    run_min: float
    no_signal_min: float
    stops_count: int
    availability_so_far: float | None


class EventResponse(BaseModel):
    accepted: bool
    live: LiveMetrics


class ResetResponse(BaseModel):
    shift_id: str
    deleted: dict[str, int]


# --- Аналитика ----------------------------------------------------------------------------------


class MachineShiftItem(BaseModel):
    shift_id: str
    product: str
    start: PlantDatetime
    oee: float | None
    availability: float | None
    performance: float | None
    quality: float | None
    oee_pct: float | None
    good: int | None
    target_good: int
    shortfall: int | None
    downtime_min: float
    data_complete: bool
    coverage_pct: float


class MachineAnalytics(BaseModel):
    machine_id: str
    products: list[str]
    shifts_count: int
    avg_oee: float | None
    avg_availability: float | None
    avg_performance: float | None
    avg_quality: float | None
    avg_oee_pct: float | None
    total_target_good: int
    total_good: int
    total_shortfall: int
    total_downtime_min: float
    minutes_by_reason: dict[str, float]
    incomplete_shifts: list[str]
    shifts: list[MachineShiftItem]


class SlowCycleItem(BaseModel):
    cycle_no: int
    end: PlantDatetime
    duration_s: float
    excess_s: float


class SlowPeriod(BaseModel):
    from_cycle: int
    to_cycle: int
    start: PlantDatetime  # начало первого медленного цикла
    end: PlantDatetime  # конец последнего
    cycles: int
    avg_duration_s: float
    lost_s: float


class SlowCyclesResponse(BaseModel):
    shift_id: str
    ideal_cycle_s: float
    ratio: float
    threshold_s: float
    cycles_total: int
    slow_cycles_count: int
    lost_seconds: float
    lost_pieces_equiv: float
    performance_loss_s: float | None  # run_time − идеальное время: вся потеря производительности
    periods: list[SlowPeriod]
    items: list[SlowCycleItem]
