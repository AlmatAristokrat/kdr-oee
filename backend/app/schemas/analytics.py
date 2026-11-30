"""Схемы аналитики: сравнение станков по сменам и замедленные циклы."""

from pydantic import BaseModel

from app.schemas.common import PlantDatetime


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
