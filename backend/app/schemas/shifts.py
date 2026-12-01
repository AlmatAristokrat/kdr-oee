"""Схемы смены: список, экран смены с расчётом OEE, таймлайн, минуты по причинам."""

from pydantic import BaseModel

from app.schemas.common import MessageOut, NoteOut, PlantDatetime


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
    """Исходная величина с единицей — для объяснения расчёта на экране."""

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
    lost_pieces_downtime: float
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


class Timeline(BaseModel):
    machine_id: str
    shift_id: str
    start: PlantDatetime
    end: PlantDatetime
    intervals: list[TimelineInterval]
    messages: list[MessageOut]
    notes: list[NoteOut]


class ShiftReasons(BaseModel):
    """Пересчёт по причинам после решения мастера: простой и OEE от категории не зависят."""

    shift_id: str
    downtime_min: float
    oee: float | None
    oee_pct: float | None
    minutes_by_reason: dict[str, float]
    unclassified_min: float
