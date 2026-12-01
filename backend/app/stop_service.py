"""Остановки: контекст для ИИ, кеш классификаций, карточка, решение мастера."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from app import models
from app.ai.classifier import classify_stop
from app.ai.prompts import PROMPT_VERSION
from app.ai.types import ClassificationResult, MessageInfo, NoteInfo, StopContext
from app.matching import StopEvidence
from app.oee import span_seconds
from app.queries import (
    ConflictError,
    classifications_for,
    decision_history,
    load_states,
    shift_evidence,
    to_spans,
)
from app.schemas import (
    AiResultOut,
    DecisionRequest,
    MasterDecisionOut,
    MatchedNoteOut,
    MessageOut,
    StopCard,
)
from app.schemas.stops import NoteRequest

_LLM_WORKERS = 4  # параллельные запросы к LLM при массовой классификации


@dataclass
class ClassificationStats:
    stops_total: int = 0
    classified: int = 0
    cached: int = 0
    by_source: dict[str, int] = field(default_factory=lambda: {"llm": 0, "rules": 0})


def _context(stop: models.StateInterval, evidence: StopEvidence) -> StopContext:
    note = evidence.note.note if evidence.note else None
    return StopContext(
        record_id=stop.record_id,
        machine_id=stop.machine_id,
        shift_id=stop.shift_id,
        start=stop.start,
        end=stop.end,
        duration_s=span_seconds(to_spans([stop])[0]),
        messages=tuple(MessageInfo(m.record_id, m.time, m.text) for m in evidence.messages),
        note=NoteInfo(note.record_id, note.start, note.end, note.text) if note else None,
    )


def shift_contexts(
    session: Session, shift: models.Shift, states: Sequence[models.StateInterval] | None = None
) -> list[StopContext]:
    """Контексты всех закрытых и открытых STOP смены; states можно передать, чтобы не читать дважды."""
    if states is None:
        states = load_states(session, shift)
    evidence = shift_evidence(session, shift)
    return [_context(s, evidence[s.record_id]) for s in states if s.state == "STOP"]


def _current_contexts(session: Session, contexts: Sequence[StopContext]) -> dict[str, StopContext]:
    """Перечитывает контексты из БД: параллельная классификация могла работать со старым снимком."""
    if not contexts:
        return {}
    session.expire_all()
    by_shift: dict[tuple[str, str], list[StopContext]] = defaultdict(list)
    for ctx in contexts:
        by_shift[(ctx.machine_id, ctx.shift_id)].append(ctx)
    result: dict[str, StopContext] = {}
    for (machine_id, shift_id), items in by_shift.items():
        shift = session.get(models.Shift, (machine_id, shift_id))
        if shift is None:
            continue
        evidence = shift_evidence(session, shift)
        for ctx in items:
            stop = session.get(models.StateInterval, ctx.record_id)
            if stop is None or stop.record_id not in evidence:
                continue
            result[stop.record_id] = _context(stop, evidence[stop.record_id])
    return result


def _save(session: Session, ctx: StopContext, result: ClassificationResult) -> models.StopClassification:
    row = models.StopClassification(
        stop_record_id=ctx.record_id,
        category=result.category,
        confidence=result.confidence,
        explanation=result.explanation,
        evidence_ids=result.evidence_ids,
        needs_clarification=result.needs_clarification,
        clarification_question=result.clarification_question,
        source=result.source,
        model=result.model,
        input_hash=ctx.input_hash(PROMPT_VERSION),
    )
    session.add(row)
    return row


def classify_contexts(session: Session, contexts: list[StopContext], force: bool = False) -> ClassificationStats:
    """Классифицирует остановки, у которых нет актуального результата. Закрытые STOP только."""
    stats = ClassificationStats(stops_total=len(contexts))
    cached = classifications_for(session, contexts)
    pending = [
        c
        for c in contexts
        if c.end is not None  # открытый STOP эмулятора ещё не закончился — классифицируем позже
        and (force or c.record_id not in cached)
    ]
    stats.cached = len(contexts) - len(pending)

    with ThreadPoolExecutor(max_workers=_LLM_WORKERS) as pool:
        results = list(pool.map(classify_stop, pending))  # без БД — можно параллельно

    # Закрываем дыру записи: пока модель считала, данные могли измениться (пришла заметка мастера).
    current = _current_contexts(session, pending)
    saved: list[ClassificationResult] = []
    for ctx, result in zip(pending, results, strict=True):
        fresh = current.get(ctx.record_id)
        if fresh is None or fresh.input_hash(PROMPT_VERSION) != ctx.input_hash(PROMPT_VERSION):
            continue  # вычисление устарело — не сохраняем его как самую свежую строку
        _save(session, ctx, result)
        saved.append(result)
    session.commit()

    stats.classified = len(saved)
    stats.by_source.update(Counter(r.source for r in saved))
    return stats


def classify_shifts(session: Session, shifts: Iterable[models.Shift], force: bool = False) -> ClassificationStats:
    contexts = [ctx for shift in shifts for ctx in shift_contexts(session, shift)]
    return classify_contexts(session, contexts, force=force)


def classify_shift_keys(session: Session, keys: Iterable[tuple[str, str]]) -> ClassificationStats:
    """Классификация после импорта: смены по ключам (machine_id, shift_id)."""
    keys = sorted(keys)
    if not keys:
        return ClassificationStats()
    shifts = session.scalars(
        select(models.Shift).where(tuple_(models.Shift.machine_id, models.Shift.shift_id).in_(keys))
    ).all()
    return classify_shifts(session, shifts)


def stop_context(session: Session, stop: models.StateInterval) -> StopContext:
    shift = session.get(models.Shift, (stop.machine_id, stop.shift_id))
    return _context(stop, shift_evidence(session, shift)[stop.record_id])


def build_card(session: Session, stop: models.StateInterval) -> StopCard:
    ctx = stop_context(session, stop)
    ai = classifications_for(session, [ctx]).get(stop.record_id)
    history = decision_history(session, [stop.record_id])[stop.record_id]
    messages = [MessageOut(record_id=m.record_id, time=m.time, text=m.text) for m in ctx.messages]
    note = None
    if ctx.note:
        shift = session.get(models.Shift, (stop.machine_id, stop.shift_id))
        matched = shift_evidence(session, shift)[stop.record_id].note
        note_row = session.get(models.MasterNote, ctx.note.record_id)
        overlap_s = matched.overlap_s if matched is not None else 0.0
        note = MatchedNoteOut(
            record_id=ctx.note.record_id,
            start=ctx.note.start,
            end=ctx.note.end,
            text=ctx.note.text,
            overlap_min=overlap_s / 60,
            author=note_row.author if note_row is not None else None,
            source=note_row.source if note_row is not None else "import",
        )
    decisions = [
        MasterDecisionOut(category=d.category, comment=d.comment, author=d.author, decided_at=d.decided_at)
        for d in history
    ]
    final = decisions[0].category if decisions else (ai.category if ai else None)
    return StopCard(
        record_id=stop.record_id,
        machine_id=stop.machine_id,
        shift_id=stop.shift_id,
        start=stop.start,
        end=stop.end,
        duration_s=ctx.duration_s,
        duration_min=ctx.duration_s / 60,
        machine_message=messages[0] if messages else None,
        extra_messages=messages[1:],
        master_note=note,
        ai=AiResultOut(
            category=ai.category,
            confidence=ai.confidence,
            explanation=ai.explanation,
            evidence_ids=list(ai.evidence_ids),
            needs_clarification=ai.needs_clarification,
            clarification_question=ai.clarification_question,
            source=ai.source,
            model=ai.model,
            classified_at=ai.created_at,
        )
        if ai
        else None,
        master_decision=decisions[0] if decisions else None,
        decision_history=decisions,
        final_category=final,
    )


def save_decision(session: Session, stop: models.StateInterval, request: DecisionRequest) -> None:
    """Новое решение мастера — новая строка; прежние остаются в истории."""
    session.add(
        models.MasterDecision(
            stop_record_id=stop.record_id,
            category=request.category,
            comment=request.comment.strip() if request.comment else None,
            author=request.author.strip(),
        )
    )
    session.commit()


def add_stop_note(session: Session, stop: models.StateInterval, request: NoteRequest) -> models.MasterNote:
    """Заметка мастера поверх интервала остановки — новое доказательство для ИИ.

    Заметка объясняет уже случившийся интервал, поэтому открытый STOP её не принимает (409).
    `record_id` строится от остановки (`S01-D0-MN0`) и не может совпасть с импортированными.
    `source=screen` отличает эту заметку от импортированных: прогон смены её не удаляет.
    `author` — уже нормализованное имя мастера (в эндпоинте к нему добавлена метка ключа).
    Прежняя заметка остаётся в базе: `matching.match_stops` берёт заметку с большим перекрытием,
    а новая покрывает остановку целиком — то есть и становится доказательством.
    """
    if stop.end is None:
        raise ConflictError(f"Остановка {stop.record_id} ещё не закончилась: заметка объясняет завершённый интервал")
    prefix = f"{stop.record_id}-MN"
    added = session.scalar(
        select(func.count())
        .select_from(models.MasterNote)
        .where(models.MasterNote.record_id.startswith(prefix, autoescape=True))
    )
    note = models.MasterNote(
        record_id=f"{prefix}{added or 0}",
        machine_id=stop.machine_id,
        shift_id=stop.shift_id,
        start=stop.start,
        end=stop.end,
        text=request.text,
        source="screen",
        author=request.author.strip(),
    )
    session.add(note)
    session.commit()
    return note
