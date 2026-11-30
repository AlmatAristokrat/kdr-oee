"""Pydantic-схемы API, разложенные по домену.

Пакет вместо одного файла на 347 строк: `common` (листья) → `shifts` / `analytics` → `stops`.
Реэкспорт ниже сохраняет привычный импорт `from app.schemas import ShiftSummary` — менять
импорты в коде не нужно.
"""

from app.schemas.analytics import (
    MachineAnalytics,
    MachineShiftItem,
    SlowCycleItem,
    SlowCyclesResponse,
    SlowPeriod,
)
from app.schemas.common import (
    ErrorResponse,
    MessageOut,
    NoteOut,
    PlantDatetime,
    StopCategory,
    pct,
)
from app.schemas.events import EventResponse, LiveMetrics, ResetResponse
from app.schemas.imports import (
    ClassificationStatsOut,
    ImportIssueOut,
    ImportPathRequest,
    ImportResponse,
    ImportSourceOut,
    TableStatsOut,
)
from app.schemas.shifts import (
    InputValue,
    ShiftListItem,
    ShiftReasons,
    ShiftSummary,
    Timeline,
    TimelineInterval,
)
from app.schemas.stops import (
    AiResultOut,
    DecisionRequest,
    DecisionResponse,
    MasterDecisionOut,
    MatchedNoteOut,
    StopCard,
    StopListItem,
)

__all__ = [
    "AiResultOut",
    "ClassificationStatsOut",
    "DecisionRequest",
    "DecisionResponse",
    "ErrorResponse",
    "EventResponse",
    "ImportIssueOut",
    "ImportPathRequest",
    "ImportResponse",
    "ImportSourceOut",
    "InputValue",
    "LiveMetrics",
    "MachineAnalytics",
    "MachineShiftItem",
    "MasterDecisionOut",
    "MatchedNoteOut",
    "MessageOut",
    "NoteOut",
    "PlantDatetime",
    "ResetResponse",
    "ShiftListItem",
    "ShiftReasons",
    "ShiftSummary",
    "SlowCycleItem",
    "SlowCyclesResponse",
    "SlowPeriod",
    "StopCard",
    "StopCategory",
    "StopListItem",
    "TableStatsOut",
    "Timeline",
    "TimelineInterval",
    "pct",
]
