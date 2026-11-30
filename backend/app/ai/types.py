"""Общие типы ИИ-модуля: что подаётся на вход классификатору и что он возвращает."""

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class MessageInfo:
    record_id: str
    time: datetime
    text: str


@dataclass(frozen=True)
class NoteInfo:
    record_id: str
    start: datetime
    end: datetime
    text: str


@dataclass(frozen=True)
class StopContext:
    """Всё, что известно об остановке: границы STOP и привязанные записи."""

    record_id: str
    machine_id: str
    shift_id: str
    start: datetime
    end: datetime | None
    duration_s: float
    messages: tuple[MessageInfo, ...] = field(default_factory=tuple)
    note: NoteInfo | None = None

    @property
    def record_ids(self) -> list[str]:
        return [m.record_id for m in self.messages] + ([self.note.record_id] if self.note else [])

    def input_hash(self, version: str) -> str:
        """Отпечаток входных данных: изменились границы, сообщение или заметка — кеш устарел."""
        payload = {
            "v": version,
            "stop": [self.record_id, self.start.isoformat(), self.end.isoformat() if self.end else None],
            "messages": [[m.record_id, m.time.isoformat(), m.text] for m in self.messages],
            "note": [self.note.record_id, self.note.start.isoformat(), self.note.end.isoformat(), self.note.text]
            if self.note
            else None,
        }
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True)
class ClassificationResult:
    category: str
    confidence: float
    explanation: str
    evidence_ids: list[str]
    needs_clarification: bool
    clarification_question: str | None
    source: str  # llm | rules
    model: str | None
