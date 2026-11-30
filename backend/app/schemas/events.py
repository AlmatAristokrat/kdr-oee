"""Схемы живого режима: показатели «на сейчас», ответ на событие, результат сброса."""

from pydantic import BaseModel

from app.schemas.common import PlantDatetime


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
