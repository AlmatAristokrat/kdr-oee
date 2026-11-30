"""Классификация по ключевым словам — работает без интернета и без ключа LLM.

Каждая запись (сообщение станка, заметка мастера) отдельно получает категорию или «нейтрально»,
затем две оценки сводятся в итог. Так же определяются противоречия и неинформативные заметки —
эти признаки использует и LLM-классификатор, чтобы флаг needs_clarification был детерминированным.
"""

import re
from dataclasses import dataclass

from app.ai.types import ClassificationResult, StopContext

# Шаблоны по категориям. \b в Python работает и для кириллицы.
_PATTERNS: dict[str, tuple[str, ...]] = {
    "поломка": (
        r"давлени",
        r"\bтеч[ьи]",
        r"утечк",
        r"авари",
        r"защит",
        r"гидр",
        r"насос",
        r"датчик",
        r"нагрев",
        r"перегрев",
        r"неисправ",
        r"поломк",
        r"сломал",
        r"ремонт",
        r"отказ\w*\s+(?:оборуд|узл|привод)",
        r"замыкани",
        r"обрыв",
    ),
    "переналадка": (
        r"режим\w*\s+настройк",
        r"\bнастройк",
        r"наладк",
        r"переналад",
        r"смен\w*\s+форм",
        r"друг\w*\s+форм",
        r"постав\w*\s+\w*\s*форм",
        r"первый\s+отлив",
        r"пробн\w*\s+отлив",
        r"пробн\w*\s+детал",
        r"смен\w*\s+издели",
        r"оснастк",  # «после установки оснастки» — готовили оснастку
        r"установк\w*\s+(?:оснастк|форм)",
        r"подготовк\w*\s+(?:оснастк|форм|станк)",
        r"переход\w*\s+на\s+(?:друг|нов)",
    ),
    "ожидание сырья": (
        r"бункер",
        r"гранул",
        r"материал",
        r"сырь",
        r"подвез",
        r"подвоз",
        r"привез",
        r"завез",
        r"достав",  # доставка / доставили
        r"биг[\s-]?бэг",
        r"мешк",
        r"нехватк",
        r"досып",
        r"сушилк",
        r"(?:ждал|ждать|ждем|ждём|ожида)\w*\s+(?:материал|сырь|гранул)",
        r"отсутств\w*\s+(?:материал|сырь|гранул|пластик|гранулят)",
        r"загрузк\w*\s+(?:материал|сырь|гранул|бункер)",
        r"нет\s+пластик",
    ),
    "иное": (
        r"\bтар[ауы]?\b",
        r"\bотк\b",
        r"пересчит",
        r"организац",
        r"собрани",
        r"уборк",
        r"инструктаж",
        r"обед",
        r"нет\s+оператор",
    ),
}

# Фразы, которые прямо говорят, что причину не записали (а не «слово из словаря не встретилось»)
_UNINFORMATIVE = (
    r"подробност\w*\s+(?:в\s+журнале\s+)?нет",
    r"нет\s+подробност",
    r"без\s+подробност",
    r"причин\w*\s+не\s+указ",
    r"причин\w*\s+не\s+зафиксирова",
    r"причин\w*\s+не\s+(?:ясн|известн|выясн)",
    r"причин\w*\s+нет",
    r"нет\s+данных",
)

# Предложения с отрицанием не используются как довод («Связь с аварией не подтверждена»)
_NEGATION = (r"не\s+подтвержд", r"не\s+связан", r"не\s+было", r"исключ\w+")

_REASON_PHRASE = {
    "поломка": "неисправность оборудования",
    "переналадка": "смену формы или наладку",
    "ожидание сырья": "нехватку материала",
    "иное": "организационную причину",
}


@dataclass(frozen=True)
class TextVerdict:
    category: str | None  # None — текст нейтрален (например, «Цикл остановлен с панели»)
    uninformative: bool = False


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?;])\s+", text.lower()) if s.strip()]


def classify_text(text: str | None) -> TextVerdict:
    """Категория одной записи по ключевым словам."""
    if not text or not text.strip():
        return TextVerdict(category=None, uninformative=True)
    lowered = text.lower()
    uninformative = any(re.search(p, lowered) for p in _UNINFORMATIVE)

    scores = dict.fromkeys(_PATTERNS, 0)
    for sentence in _sentences(text):
        if any(re.search(n, sentence) for n in _NEGATION):
            continue
        for category, patterns in _PATTERNS.items():
            scores[category] += sum(1 for p in patterns if re.search(p, sentence))

    best = max(scores.values())
    if best == 0:
        return TextVerdict(category=None, uninformative=uninformative)
    leaders = [c for c, s in scores.items() if s == best]
    return TextVerdict(category=leaders[0] if len(leaders) == 1 else None, uninformative=uninformative)


@dataclass(frozen=True)
class EvidenceAssessment:
    """Детерминированная оценка пары записей — общая для правил и для проверки ответа LLM."""

    message: TextVerdict | None  # None — сообщения нет
    note: TextVerdict | None  # None — заметки нет

    @property
    def missing_record(self) -> bool:
        return self.message is None or self.note is None

    @property
    def note_uninformative(self) -> bool:
        """Заметка прямо говорит, что причину не зафиксировали.

        «Слово из словаря не встретилось» — не повод спрашивать мастера: перифраз в незнакомых
        словах всё равно объясняет остановку. Уточнение требуют только отсутствие записи,
        противоречие и явная неинформативность.
        """
        return self.note is not None and self.note.uninformative

    @property
    def conflict(self) -> bool:
        return bool(
            self.message
            and self.note
            and self.message.category
            and self.note.category
            and self.message.category != self.note.category
        )

    @property
    def needs_clarification(self) -> bool:
        return self.missing_record or self.note_uninformative or self.conflict


def assess(ctx: StopContext) -> EvidenceAssessment:
    message_text = " ".join(m.text for m in ctx.messages) if ctx.messages else None
    return EvidenceAssessment(
        message=classify_text(message_text) if message_text is not None else None,
        note=classify_text(ctx.note.text) if ctx.note else None,
    )


def _quote_message(ctx: StopContext) -> str:
    m = ctx.messages[0]
    return f"станок сообщил «{m.text}» ({m.record_id})"


def _quote_note(ctx: StopContext) -> str:
    note = ctx.note  # вызывается только при наличии заметки; локальная переменная сужает тип
    assert note is not None
    return f"мастер записал «{note.text.rstrip('.')}» ({note.record_id})"


def clarification_question(ctx: StopContext, a: EvidenceAssessment, category: str) -> str:
    if a.conflict:
        message, note = a.message, a.note
        # Свойство conflict истинно только когда обе записи есть и расходятся по категории
        assert message is not None and note is not None
        return (
            f"Сообщение станка указывает на «{message.category}», а заметка мастера — на «{note.category}». "
            f"Какая причина остановки {ctx.record_id} верна?"
        )
    if ctx.note is None:
        return f"Заметки мастера по остановке {ctx.record_id} нет. Подтвердите причину: «{category}»?"
    if not ctx.messages:
        return f"Сообщения станка по остановке {ctx.record_id} нет. Подтвердите причину: «{category}»?"
    return (
        f"Заметка {ctx.note.record_id} не объясняет причину. Что произошло во время остановки "
        f"{ctx.record_id}? Предварительно — «{category}»."
    )


def classify_by_rules(ctx: StopContext) -> ClassificationResult:
    a = assess(ctx)
    msg_cat = a.message.category if a.message else None
    note_cat = a.note.category if a.note and not a.note.uninformative else None

    if msg_cat and note_cat and msg_cat == note_cat:
        category, confidence = msg_cat, 0.9
    elif msg_cat and note_cat:
        # Противоречие: мастер видел остановку своими глазами — его версия вероятнее
        category, confidence = note_cat, 0.5
    elif note_cat:
        category, confidence = note_cat, 0.75  # сообщение нейтральное («Цикл остановлен с панели»)
    elif msg_cat:
        category, confidence = msg_cat, 0.6
    else:
        category, confidence = "иное", 0.3

    if a.needs_clarification:
        confidence = min(confidence, 0.6)

    parts = []
    if ctx.messages:
        parts.append(_quote_message(ctx))
    else:
        parts.append("сообщения станка нет")
    if ctx.note:
        parts.append(_quote_note(ctx))
    else:
        parts.append("заметки мастера нет")
    facts = ", ".join(parts)
    facts = facts[0].upper() + facts[1:]

    if a.conflict:
        verdict = (
            f"записи противоречат друг другу; заметка мастера указывает на {_REASON_PHRASE[category]}, "
            f"поэтому предварительно — «{category}»"
        )
    elif msg_cat or note_cat:
        verdict = f"это указывает на {_REASON_PHRASE[category]} — «{category}»"
    else:
        verdict = f"причина из записей не ясна, предварительно — «{category}»"

    evidence = [m.record_id for m in ctx.messages[:1]] + ([ctx.note.record_id] if ctx.note else [])
    return ClassificationResult(
        category=category,
        confidence=confidence,
        explanation=f"{facts}: {verdict}.",
        evidence_ids=evidence,
        needs_clarification=a.needs_clarification,
        clarification_question=clarification_question(ctx, a, category) if a.needs_clarification else None,
        source="rules",
        model=None,
    )
