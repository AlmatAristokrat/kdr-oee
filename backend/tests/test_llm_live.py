"""Живой вызов классификатора на эталонной смене S01 (маркер llm).

Тесты идут в сеть и запускаются только через `task test-llm`: настройки модели берутся из
окружения/.env как есть. Без настроенной модели весь модуль пропускается, поэтому команда
завершается успешно и без ключа. Сеть здесь — единственная: обычный `task test` эти тесты не берёт.
"""

import csv
import io
from datetime import datetime
from pathlib import Path

import pytest

from app.ai import classify_stop, llm_available, model_name
from app.ai.types import MessageInfo, NoteInfo, StopContext
from app.config import get_settings

S01_DIR = Path(__file__).parent / "fixtures" / "S01"
SETTINGS = get_settings()
# anthropic умеет авторизоваться профилем `ant auth login`; для теста нужен явный ключ или модель
READY = llm_available(SETTINGS) and (SETTINGS.llm_provider != "anthropic" or bool(SETTINGS.anthropic_api_key))

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(not READY, reason="модель не настроена: задайте LLM_PROVIDER/LLM_MODEL и ключ в .env"),
]


def _rows(name: str) -> list[dict[str, str]]:
    text = (S01_DIR / name).read_text(encoding="utf-8-sig")
    return list(csv.DictReader(io.StringIO(text)))


def _context(stop_id: str) -> StopContext:
    """Остановка S01-D0 / S01-D2 с сообщением станка и заметкой мастера из эталонных CSV."""
    state = next(row for row in _rows("states.csv") if row["record_id"] == stop_id)
    number = stop_id.rsplit("-", 1)[1][1:]  # D0 -> 0
    prefix = stop_id.split("-")[0]
    message = next(row for row in _rows("messages.csv") if row["record_id"] == f"{prefix}-A{number}")
    note = next(row for row in _rows("notes.csv") if row["record_id"] == f"{prefix}-N{number}")
    start = datetime.fromisoformat(state["start"])
    end = datetime.fromisoformat(state["end"])
    return StopContext(
        record_id=stop_id,
        machine_id=state["machine_id"],
        shift_id=state["shift_id"],
        start=start,
        end=end,
        duration_s=(end - start).total_seconds(),
        messages=(
            MessageInfo(
                record_id=message["record_id"], time=datetime.fromisoformat(message["time"]), text=message["message"]
            ),
        ),
        note=NoteInfo(
            record_id=note["record_id"],
            start=datetime.fromisoformat(note["start"]),
            end=datetime.fromisoformat(note["end"]),
            text=note["comment"],
        ),
    )


@pytest.mark.parametrize(("stop_id", "expected"), [("S01-D0", "поломка"), ("S01-D2", "ожидание сырья")])
def test_live_classification_links_both_records(stop_id: str, expected: str) -> None:
    context = _context(stop_id)

    result = classify_stop(context, SETTINGS)

    assert result.source == "llm", f"ответила не модель: {result.source} ({model_name(SETTINGS)})"
    assert result.category == expected
    # Объяснение обязано ссылаться на сообщение станка и заметку мастера
    assert context.messages[0].record_id in result.explanation
    assert context.note is not None and context.note.record_id in result.explanation
