"""Привязка сообщений станка и заметок мастера к остановкам STOP (чистые функции, без БД).

Правила кейса:
- сообщение относится к остановке, если его time попадает в [start, end) STOP того же станка и смены;
- заметка привязывается по пересечению интервалов. Заметка объясняет одно событие, поэтому
  каждая заметка уходит к той остановке, с которой пересекается сильнее всего; если у остановки
  несколько заметок — берётся заметка с наибольшим пересечением, а при равном пересечении —
  написанная мастером на экране (source=screen), затем записанная позже (мастер уточнил запись).
- длительность остановки — строго по границам STOP, заметка на неё не влияет.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

# Открытый STOP (живой режим, end ещё неизвестен) считаем длящимся «до бесконечности».
_OPEN_END = datetime(9000, 1, 1, tzinfo=UTC)


class Interval(Protocol):
    record_id: str
    start: datetime
    end: datetime | None


class TimedRecord(Protocol):
    record_id: str
    time: datetime


@dataclass(frozen=True)
class NoteMatch:
    note: Interval
    overlap_s: float


@dataclass
class StopEvidence:
    """Что известно об одной остановке: сообщения контроллера и заметка мастера."""

    stop: Interval
    messages: list[TimedRecord] = field(default_factory=list)  # по времени
    note: NoteMatch | None = None

    @property
    def message(self) -> TimedRecord | None:
        return self.messages[0] if self.messages else None


def _end(interval: Interval) -> datetime:
    return interval.end if interval.end is not None else _OPEN_END


def overlap_seconds(a: Interval, b: Interval) -> float:
    """Длина пересечения полуинтервалов [start, end) в секундах (0, если не пересекаются)."""
    start = max(a.start, b.start)
    end = min(_end(a), _end(b))
    return max(0.0, (end - start).total_seconds())


def contains(interval: Interval, moment: datetime) -> bool:
    return interval.start <= moment < _end(interval)


def _recorded_at(note: Interval) -> datetime:
    """Когда заметка записана; если отметки нет (чистые интервалы в тестах) — её начало."""
    created_at = getattr(note, "created_at", None)
    return created_at if created_at is not None else note.start


def _preferred_note(candidate: Interval, current: Interval) -> bool:
    """Какая из двух заметок с равным перекрытием главнее.

    Сначала приоритет источника: заметка, написанная мастером на экране (`source=screen`), — это
    человеческий ввод, а не реплика журнала, поэтому она остаётся доводом при равном перекрытии.
    Дальше — прежнее правило: позже записанная заметка главнее, потому что мастер уточнил запись.

    `start` остаётся запасным упорядочением только при равном `created_at` — у интервалов без отметки
    записи (чистые входы `matching`) и у заметок, загруженных одним импортом с одним временем записи.
    """
    candidate_screen = getattr(candidate, "source", None) == "screen"
    current_screen = getattr(current, "source", None) == "screen"
    if candidate_screen != current_screen:
        return candidate_screen
    candidate_at, current_at = _recorded_at(candidate), _recorded_at(current)
    if candidate_at != current_at:
        return candidate_at > current_at
    return candidate.start > current.start


def match_stops(
    stops: Sequence[Interval],
    messages: Iterable[TimedRecord],
    notes: Iterable[Interval],
) -> dict[str, StopEvidence]:
    """Сопоставляет записи с остановками одной смены. Ключ результата — record_id остановки."""
    evidence = {stop.record_id: StopEvidence(stop=stop) for stop in stops}

    for message in sorted(messages, key=lambda m: m.time):
        for stop in stops:
            if contains(stop, message.time):
                evidence[stop.record_id].messages.append(message)
                break  # интервалы STOP не пересекаются — подходит максимум одна остановка

    for note in notes:
        best_stop, best_overlap = None, 0.0
        for stop in stops:
            ov = overlap_seconds(stop, note)
            if ov > best_overlap:
                best_stop, best_overlap = stop, ov
        if best_stop is None:
            continue
        current = evidence[best_stop.record_id].note
        # Ничья по перекрытию — сначала заметка с экрана, затем записанная позже: мастер уточнил
        # запись, и доказательством должна стать именно уточнённая, а не первая из журнала.
        if (
            current is None
            or best_overlap > current.overlap_s
            or (best_overlap == current.overlap_s and _preferred_note(note, current.note))
        ):
            evidence[best_stop.record_id].note = NoteMatch(note=note, overlap_s=best_overlap)

    return evidence


def unmatched_messages(stops: Sequence[Interval], messages: Iterable[TimedRecord]) -> list[TimedRecord]:
    return [m for m in messages if not any(contains(s, m.time) for s in stops)]


def unmatched_notes(stops: Sequence[Interval], notes: Iterable[Interval]) -> list[Interval]:
    return [n for n in notes if not any(overlap_seconds(s, n) > 0 for s in stops)]
