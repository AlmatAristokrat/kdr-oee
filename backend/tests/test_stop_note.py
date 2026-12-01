"""Заметка мастера с экрана остановки: замена бумажного журнала и новое доказательство для ИИ.

Проверяем три вещи приёмки: пишущая ручка закрыта ключом, заметка возвращает свежую карточку,
и вердикт ИИ пересчитывается по новому тексту (правила без LLM — LLM_PROVIDER=none в conftest).
"""

from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import models
from app.config import get_settings
from tests.conftest import S01_DIR

KEY = "site-secret-key"

# Заметка мастера, которой не было в CSV: она объясняет остановку ожиданием сырья,
# хотя сообщение станка говорит про давление в контуре.
NOTE = "Ждали гранулу, машина стояла без материала"


@contextmanager
def _key_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Настройки кешированы (lru_cache) — включаем ключ и чистим кеш, как в test_ops."""
    monkeypatch.setenv("API_KEY", KEY)
    get_settings.cache_clear()
    try:
        yield
    finally:
        get_settings.cache_clear()


def _import(client: TestClient, headers: dict[str, str] | None = None) -> None:
    resp = client.post("/api/import", json={"path": str(S01_DIR)}, headers=headers or {})
    assert resp.status_code == 200, resp.text


def test_note_requires_api_key(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Без ключа заметка не пишется: это тот же пишущий журнал, что и решения мастера."""
    with _key_on(monkeypatch):
        _import(client, {"X-API-Key": KEY})

        resp = client.post("/api/stops/S01-D0/note", json={"text": NOTE})
        assert resp.status_code == 401
        assert "ключ" in resp.json()["detail"].lower()

        # С ключом — проходит
        resp = client.post("/api/stops/S01-D0/note", json={"text": NOTE}, headers={"X-API-Key": KEY})
        assert resp.status_code == 200, resp.text
        assert resp.json()["master_note"]["text"] == NOTE


def test_note_becomes_evidence_and_ai_recomputes(client: TestClient, session: Session) -> None:
    """Заметка покрывает интервал STOP целиком — она вытесняет импортированную (S01-N0: 29 из 30 мин)."""
    _import(client)

    before = client.get("/api/stops/S01-D0").json()
    assert before["master_note"]["record_id"] == "S01-N0"
    assert before["ai"]["category"] == "поломка"
    assert before["ai"]["evidence_ids"] == ["S01-A0", "S01-N0"]
    assert before["ai"]["needs_clarification"] is False

    resp = client.post("/api/stops/S01-D0/note", json={"text": NOTE})
    assert resp.status_code == 200, resp.text
    card = resp.json()

    # 1. Карточка вернулась сразу — отдельный GET не нужен
    assert card["record_id"] == "S01-D0"
    assert card["master_note"]["text"] == NOTE
    assert card["master_note"]["record_id"] == "S01-D0-MN0"
    # 2. Новая заметка покрывает всю остановку (30 мин) и побеждает по перекрытию
    assert card["master_note"]["overlap_min"] == 30
    # 3. Вердикт пересчитан по новому тексту: правила видят и «гранулу», и «материал»
    assert card["ai"]["category"] == "ожидание сырья"
    assert card["ai"]["confidence"] == 0.5
    # Сообщение станка и заметка расходятся — ИИ честно просит уточнения
    assert card["ai"]["needs_clarification"] is True
    assert card["ai"]["evidence_ids"] == ["S01-A0", "S01-D0-MN0"]
    assert NOTE in card["ai"]["explanation"]

    # Импортированные заметки (S01-N0, S01-N2) не удалены: журнал не перезаписывается
    assert session.scalar(select(func.count()).select_from(models.MasterNote)) == 3


def test_second_note_gets_new_record_id(client: TestClient, session: Session) -> None:
    """Повторная заметка добавляется рядом: идентификатор не сталкивается с первой."""
    _import(client)
    first = client.post("/api/stops/S01-D0/note", json={"text": NOTE})
    assert first.status_code == 200, first.text

    second = client.post("/api/stops/S01-D0/note", json={"text": "Подвезли гранулу, запустились", "author": "Иванов"})
    assert second.status_code == 200, second.text
    card = second.json()

    ids = set(session.scalars(select(models.MasterNote.record_id)).all())
    assert {"S01-N0", "S01-D0-MN0", "S01-D0-MN1"} <= ids
    assert len(ids) == 4  # S01-N0, S01-N2 и две новые
    # Перекрытие у обеих новых одинаковое (весь интервал) — выигрывает записанная позже:
    # мастер уточнил запись, и доказательством должна стать именно уточнённая заметка
    assert card["master_note"]["record_id"] == "S01-D0-MN1"
    assert card["master_note"]["text"] == "Подвезли гранулу, запустились"
    assert card["ai"]["category"] == "ожидание сырья"


def test_note_on_open_stop_conflicts(client: TestClient, session: Session) -> None:
    """Открытый STOP заметку не принимает: заметка объясняет завершённый интервал."""
    _import(client)
    stop = session.get(models.StateInterval, "S01-D2")
    assert stop is not None
    stop.end = None  # как в живом режиме: остановка ещё длится
    session.commit()

    resp = client.post("/api/stops/S01-D2/note", json={"text": NOTE})
    assert resp.status_code == 409
    assert "не закончилась" in resp.json()["detail"]
    assert session.scalar(select(func.count()).select_from(models.MasterNote)) == 2  # S01-N0, S01-N2 — без новых


def test_note_validation_and_unknown_stop(client: TestClient) -> None:
    _import(client)

    empty = client.post("/api/stops/S01-D0/note", json={"text": "   "})
    assert empty.status_code == 422
    long_text = client.post("/api/stops/S01-D0/note", json={"text": "я" * 2001})
    assert long_text.status_code == 422

    missing = client.post("/api/stops/S01-D9/note", json={"text": NOTE})
    assert missing.status_code == 404
