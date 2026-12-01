"""Живость и готовность: по этим эндпоинтам стартует compose и решается, пускать ли трафик.

`/api/live` — процесс жив (БД не трогаем), `/api/ready` — БД отвечает и схема на голове миграций.
Тесты работают на `create_all` в отдельной тестовой базе, поэтому миграционную таблицу
`alembic_version` ставят вручную.
"""

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.api import health as health_module
from app.cli.migrate import head_revision
from app.db import engine, make_engine

# Порт закрыт — соединение падает на connect, как у недоступной БД
BROKEN_DB_URL = "postgresql+psycopg://oee:oee@127.0.0.1:1/oee_test"


def test_health_ok(client: TestClient) -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_live_200_without_db(client: TestClient, monkeypatch) -> None:
    """`/api/live` не обращается к БД: даже сломанный движок не даёт 503."""
    broken = make_engine(BROKEN_DB_URL)
    monkeypatch.setattr(health_module, "engine", broken)
    resp = client.get("/api/live")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_ready_503_when_db_broken(client: TestClient, monkeypatch) -> None:
    broken = make_engine(BROKEN_DB_URL)
    monkeypatch.setattr(health_module, "engine", broken)
    resp = client.get("/api/ready")
    assert resp.status_code == 503
    assert resp.json()["status"] == "unavailable"


def test_health_stays_200_when_db_broken(client: TestClient, monkeypatch) -> None:
    """Сводка для человека и фронтенда 200 всегда, проблема видна в поле `db`."""
    broken = make_engine(BROKEN_DB_URL)
    monkeypatch.setattr(health_module, "engine", broken)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "degraded"


def _stamp(revision: str) -> None:
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conn.execute(text("DELETE FROM alembic_version"))
        conn.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": revision})


def test_ready_200_when_migrations_at_head(client: TestClient) -> None:
    head = head_revision()
    assert head, "каталог миграций должен содержать голову"
    _stamp(head)
    try:
        resp = client.get("/api/ready")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["db"] == "ok"
        assert body["migrations"] == head
        # LLM в тестах выключен — это деградация, а не повод не пускать трафик
        assert body["llm_ready"] is False
    finally:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE alembic_version"))


def test_ready_503_when_migrations_behind(client: TestClient) -> None:
    _stamp("0000")
    try:
        resp = client.get("/api/ready")
        assert resp.status_code == 503
        assert resp.json()["migrations"] == "0000"
    finally:
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE alembic_version"))
