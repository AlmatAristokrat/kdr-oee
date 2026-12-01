"""Эксплуатация: ключ API на пишущих эндпоинтах, лимиты загрузки, JSON-журнал с идентификатором.

Настройки кешированы (`lru_cache`), поэтому окружение меняем и кеш чистим: `override_settings`.
"""

import io
import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from app import models
from app.config import get_settings
from app.main import RequestIdMiddleware, configure_logging
from tests.conftest import S01_DIR

KEY = "site-secret-key"


@contextmanager
def override_settings(monkeypatch: pytest.MonkeyPatch, **values: str) -> Iterator[None]:
    """Временно переопределить настройки. После теста кеш пуст — окружение уже восстановлено."""
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()
    try:
        yield
    finally:
        get_settings.cache_clear()


def test_writes_require_api_key_but_reads_stay_public(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    with override_settings(monkeypatch, API_KEY=KEY):
        # Без ключа — 401 в общем конверте ошибок
        resp = client.post("/api/import", json={"path": str(S01_DIR)})
        assert resp.status_code == 401
        assert "ключ" in resp.json()["detail"].lower()

        # Неверный ключ — тоже 401
        resp = client.post("/api/import", json={"path": str(S01_DIR)}, headers={"X-API-Key": "wrong-key"})
        assert resp.status_code == 401

        # С ключом — импорт проходит
        resp = client.post("/api/import", json={"path": str(S01_DIR)}, headers={"X-API-Key": KEY})
        assert resp.status_code == 200

        # Чтение остаётся публичным: экран смены не знает ключа
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/shifts/S01/summary").status_code == 200


def test_key_is_off_by_default(client: TestClient) -> None:
    """Пустой API_KEY — защита выключена, демо и жюри работают без настройки."""
    assert get_settings().api_key == ""
    assert client.post("/api/import", json={"path": str(S01_DIR)}).status_code == 200


def test_decision_author_comes_from_key(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    with override_settings(monkeypatch, API_KEY=KEY, API_KEY_AUTHOR="смена А, мастер"):
        client.post("/api/import", json={"path": str(S01_DIR)}, headers={"X-API-Key": KEY})
        resp = client.post(
            "/api/stops/S01-D0/decision",
            json={"category": "иное", "author": "Иванов"},
            headers={"X-API-Key": KEY},
        )
        assert resp.status_code == 200
        # Имя мастера сохраняется, но рядом всегда стоит метка ключа
        assert resp.json()["stop"]["master_decision"]["author"] == "Иванов (смена А, мастер)"


def test_decision_default_author_is_replaced_by_key_label(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Имя из тела — значение по умолчанию «мастер»: в журнале остаётся только метка ключа."""
    with override_settings(monkeypatch, API_KEY=KEY, API_KEY_AUTHOR="цех-1"):
        client.post("/api/import", json={"path": str(S01_DIR)}, headers={"X-API-Key": KEY})
        resp = client.post(
            "/api/stops/S01-D0/decision",
            json={"category": "иное"},
            headers={"X-API-Key": KEY},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["stop"]["master_decision"]["author"] == "цех-1"


def test_long_author_keeps_key_label(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Обрезка до 128 символов режет имя, а метка ключа остаётся в конце."""
    with override_settings(monkeypatch, API_KEY=KEY, API_KEY_AUTHOR="цех-1"):
        client.post("/api/import", json={"path": str(S01_DIR)}, headers={"X-API-Key": KEY})
        resp = client.post(
            "/api/stops/S01-D0/decision",
            json={"category": "иное", "author": "И" * 128},
            headers={"X-API-Key": KEY},
        )
        assert resp.status_code == 200, resp.text
        author = resp.json()["stop"]["master_decision"]["author"]
        assert len(author) == 128
        assert author.endswith(" (цех-1)")
        assert author.startswith("И" * 10)


def test_oversized_upload_413(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Размер проверяется до чтения файлов в память."""
    content = b"machine_id,shift_id,record_id,start,end,state\n" + b"x" * 4096
    with override_settings(monkeypatch, MAX_UPLOAD_BYTES="1024"):
        resp = client.post("/api/import", files=[("files", ("states.csv", content, "text/csv"))])
    assert resp.status_code == 413
    assert "лимит" in resp.json()["detail"].lower()


def test_too_many_uploaded_files_413(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    files = [("files", (f"f{i}.csv", b"a,b\n1,2\n", "text/csv")) for i in range(11)]
    resp = client.post("/api/import", files=files)
    assert resp.status_code == 413
    assert "много файлов" in resp.json()["detail"].lower()


def test_import_row_limit_413_leaves_db_empty(
    client: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Лимит строк считаем до импорта — в БД ничего не остаётся."""
    with override_settings(monkeypatch, MAX_IMPORT_ROWS="1"):
        resp = client.post("/api/import", json={"path": str(S01_DIR)})
    assert resp.status_code == 413
    assert session.scalar(select(func.count()).select_from(models.Shift)) == 0


def test_json_log_line_carries_request_id() -> None:
    """Запись журнала — одна JSON-строка, и в ней идентификатор запроса из заголовка."""
    buffer = io.StringIO()
    configure_logging(level="INFO", json_logs=True, stream=buffer)
    probe_log = logging.getLogger("app.probe")

    async def probe(_request: Request) -> JSONResponse:
        probe_log.info("проверка журнала")
        return JSONResponse({"ok": True})

    probe_app = Starlette(routes=[Route("/probe", probe)])
    probe_app.add_middleware(RequestIdMiddleware)
    try:
        with TestClient(probe_app) as probe_client:
            resp = probe_client.get("/probe", headers={"X-Request-ID": "req-42"})
        assert resp.status_code == 200
        assert resp.headers["X-Request-ID"] == "req-42"

        lines = [json.loads(line) for line in buffer.getvalue().splitlines() if line.strip()]
        line = next(item for item in lines if item["msg"] == "проверка журнала")
        assert line["request_id"] == "req-42"
        assert line["path"] == "/probe"
        assert {"ts", "level", "logger", "msg"} <= set(line)
    finally:
        configure_logging()  # вернуть журнал из настроек: в тестах это текст и WARNING


def test_request_id_is_generated(client: TestClient) -> None:
    """Без входящего заголовка идентификатор всё равно есть — свой, для поиска по журналу."""
    resp = client.get("/api/live")
    assert resp.headers["X-Request-ID"]
