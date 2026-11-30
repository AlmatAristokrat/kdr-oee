"""Перифразы в правилах: заметка, объясняющая остановку незнакомыми словами, не требует уточнения.

Наборы — собственные формулировки (не из сидов). Проверяем обе стороны:
1. словарь категорий покрывает типичные перифразы про оснастку и подвоз материала;
2. «слово не из словаря» больше не равно «заметка неинформативна» — уточнение требуют только
   отсутствие записи, противоречие и явное «причину не зафиксировали».
"""

from datetime import datetime, timedelta, timezone

import pytest

from app.ai.fallback_rules import assess, classify_by_rules, classify_text
from app.ai.types import MessageInfo, NoteInfo, StopContext

TZ = timezone(timedelta(hours=5))
START = datetime(2026, 11, 1, 9, 40, tzinfo=TZ)


def ctx(message: str | None, note: str | None, rid: str = "P-E0") -> StopContext:
    return StopContext(
        record_id=rid,
        machine_id="TPA-01",
        shift_id="P",
        start=START,
        end=START + timedelta(minutes=30),
        duration_s=1800,
        messages=(MessageInfo("P-A0", START + timedelta(seconds=7), message),) if message else (),
        note=NoteInfo("P-N0", START + timedelta(minutes=1), START + timedelta(minutes=30), note) if note else None,
    )


# Пары, где заметка пересказывает причину своими словами: уточнение не нужно
PARAPHRASE_PAIRS = [
    (
        "Подача гранулята прервана",
        "Биг-бэг привезли с соседнего участка, затем запустились.",
        "ожидание сырья",
    ),
    (
        "Режим ручной наладки",
        "После установки оснастки приняли пробную деталь.",
        "переналадка",
    ),
    (
        "Материал не поступал в бункер",
        "Соседний участок доставил мешки с полипропиленом к 11:20.",
        "ожидание сырья",
    ),
    (
        "Станок вышел на режим наладки",
        "Меняли оснастку под новое изделие, сняли пробную деталь.",
        "переналадка",
    ),
    (
        "Цикл остановлен с панели",
        "Ждали, пока привезут гранулят, потом продолжили.",
        "ожидание сырья",
    ),
]

# Пары, где состояние станка говорит о поломке, а заметка описывает устранение без терминов
PLAIN_WORDS_PAIRS = [
    (
        "Сработала защита по давлению",
        "Слесарь всё поправил, линия работает.",
        "поломка",
    ),
    (
        "Аварийный останов привода",
        "Приехал наладчик, заменил узел, станок в работе.",
        "поломка",
    ),
]

# Эти остановки обязаны остаться с вопросом мастеру
STILL_UNRESOLVED = [
    ("Автоматический цикл прерван", "Вернулись к работе. Подробностей в журнале нет.", "иное"),
    ("Цикл остановлен с панели", "При передаче смены причину не зафиксировали.", "иное"),
    ("Автоматический цикл прерван", "Причину не указали, работа продолжилась.", "иное"),
    (
        "Сработала защита гидронасоса",
        "В сменном журнале указано ожидание материала. Связь с аварией не подтверждена.",
        "ожидание сырья",
    ),
]


@pytest.mark.parametrize(("message", "note", "category"), PARAPHRASE_PAIRS)
def test_paraphrase_note_classifies_without_clarification(message: str, note: str, category: str) -> None:
    r = classify_by_rules(ctx(message, note))
    assert r.category == category
    assert r.needs_clarification is False
    assert r.clarification_question is None
    assert r.confidence > 0.6
    assert "P-N0" in r.explanation


@pytest.mark.parametrize(("message", "note", "category"), PLAIN_WORDS_PAIRS)
def test_unknown_words_in_note_do_not_force_clarification(message: str, note: str, category: str) -> None:
    """Заметка в незнакомых словах не повод спрашивать: причину она называет."""
    r = classify_by_rules(ctx(message, note))
    assert r.category == category
    assert r.needs_clarification is False
    a = assess(ctx(message, note))
    assert a.note is not None and a.note.category is None  # словаря действительно не хватило
    assert a.note_uninformative is False


@pytest.mark.parametrize(("message", "note", "category"), STILL_UNRESOLVED)
def test_unresolved_stops_still_require_clarification(message: str, note: str, category: str) -> None:
    r = classify_by_rules(ctx(message, note))
    assert r.category == category
    assert r.needs_clarification is True
    assert r.clarification_question and r.confidence <= 0.6


def test_missing_note_still_requires_clarification() -> None:
    r = classify_by_rules(ctx("Сработала защита по давлению", None))
    assert r.needs_clarification is True
    assert "Заметки мастера" in r.clarification_question


def test_missing_message_still_requires_clarification() -> None:
    r = classify_by_rules(ctx(None, "После установки оснастки приняли пробную деталь."))
    assert r.category == "переналадка" and r.needs_clarification is True


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Биг-бэг подвезли к концу смены", "ожидание сырья"),
        ("Завезли материал из соседнего цеха", "ожидание сырья"),
        ("Готовили оснастку под новую форму", "переналадка"),
        ("После установки оснастки сделали пробную деталь", "переналадка"),
        ("Слесарь всё поправил", None),
    ],
)
def test_classify_text_lexicon(text: str, expected: str | None) -> None:
    assert classify_text(text).category == expected


def test_negation_does_not_count_as_breakdown_evidence() -> None:
    """«Связь с аварией не подтверждена» — не довод за поломку."""
    verdict = classify_text("Связь с аварией не подтверждена.")
    assert verdict.category is None


@pytest.mark.parametrize(
    "text",
    [
        "Причину не зафиксировали.",
        "При передаче смены причину не зафиксировали.",
        "Причина не указана.",
        "Причину не указали, работа продолжилась.",
    ],
)
def test_explicitly_uninformative_notes(text: str) -> None:
    assert classify_text(text).uninformative is True
