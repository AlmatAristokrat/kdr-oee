"""Схемы остановок: запись журнала, карточка с вердиктом ИИ, решение мастера."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.oee import CATEGORIES
from app.schemas.common import MessageOut, NoteOut, PlantDatetime, StopCategory
from app.schemas.shifts import ShiftReasons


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
    """Заметка мастера с величиной перекрытия остановки — видно, почему она привязана."""

    overlap_min: float
    # Имя мастера есть только у заметки с экрана; импорт и события автора не знают
    author: str | None
    source: Literal["import", "event", "screen"]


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


class DecisionResponse(BaseModel):
    stop: StopCard
    shift: ShiftReasons


# Текст заметки обрезается по краям до проверки длины: заметка из одних пробелов — не заметка
NoteText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class NoteRequest(BaseModel):
    """Заметка мастера, написанная прямо на экране остановки — замена бумажному журналу."""

    text: NoteText
    author: str = Field(default="мастер", min_length=1, max_length=128)
