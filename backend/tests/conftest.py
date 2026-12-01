"""Общие фикстуры. Тесты работают только с TEST_DATABASE_URL и не трогают рабочую базу.

Переменные окружения задаются до первого импорта `app.*`: движок создаётся при импорте. Из `.env`
(его читает Taskfile) на тесты не должны влиять ни ключи, ни провайдер модели, ни шина — поэтому
тестовые значения выставляются явно. Исключение — прогон `-m llm`: там настройки модели берутся
из окружения/.env, иначе живой вызов проверить нельзя.
"""

import os
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import inspect, make_url, text
from sqlalchemy.engine import Engine

DEFAULT_TEST_DATABASE_URL = "postgresql+psycopg://oee:oee@localhost:5432/oee_test"


def _marker_expression(argv: list[str]) -> str:
    """Выражение `-m` из аргументов pytest: по нему отличаем прогон llm-тестов."""
    for index, arg in enumerate(argv):
        if arg == "-m" and index + 1 < len(argv):
            return argv[index + 1]
        if arg.startswith("-m") and len(arg) > 2:
            return arg[2:]
    return ""


LLM_RUN = _marker_expression(sys.argv).strip() == "llm"

# Рабочая база — только для предохранителя и теста «её не тронули»; приложение к ней не подключается
WORKING_DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "").strip() or DEFAULT_TEST_DATABASE_URL
FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _same_database(left: str, right: str) -> bool:
    try:
        a, b = make_url(left), make_url(right)
    except Exception:
        return left == right
    return (a.drivername, a.host, a.port, a.database) == (b.drivername, b.host, b.port, b.database)


def _working_url() -> str:
    """DATABASE_URL из окружения или .env — до того, как conftest подменит его тестовым."""
    if WORKING_DATABASE_URL:
        return WORKING_DATABASE_URL
    from app.config import Settings

    return Settings().database_url


if _same_database(TEST_DATABASE_URL, _working_url()):
    raise pytest.UsageError(
        "TEST_DATABASE_URL совпадает с DATABASE_URL: тесты затёрли бы рабочую базу. "
        "Задайте отдельную базу, например postgresql+psycopg://oee:oee@localhost:5432/oee_test"
    )

# Дальше приложение видит только тестовую базу
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["DATA_DIR"] = str(FIXTURES_DIR)
os.environ["AUTO_IMPORT_ON_START"] = "false"
# Схема в тестах — через create_all в отдельной базе: быстро и не зависит от рабочей
os.environ["AUTO_MIGRATE"] = "false"
# Шина в обычных тестах не нужна; сами bus-тесты берут RABBITMQ_URL из окружения
os.environ["EVENT_BUS"] = "none"
# Ключ выключен по умолчанию (как в демо); тест защиты ставит его сам через monkeypatch
os.environ["API_KEY"] = ""
# Логи в тестах — обычный текст без DEBUG-шума; отдельный тест включает JSON в свой буфер
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["LOG_JSON"] = "false"

if not LLM_RUN:
    # .env площадки не должен включать сеть в обычном прогоне: правила вместо модели
    os.environ["LLM_PROVIDER"] = "none"
    os.environ["LLM_MODEL"] = ""
    os.environ["ANTHROPIC_API_KEY"] = ""
    os.environ["OPENAI_API_KEY"] = ""
    os.environ["OPENAI_BASE_URL"] = "http://127.0.0.1:1/v1"
    os.environ["EMBEDDINGS_BASE_URL"] = ""
    os.environ["EMBEDDINGS_API_KEY"] = ""
    os.environ["EMBEDDINGS_MODEL"] = ""

from app import models  # noqa: E402, F401 — регистрирует таблицы в Base.metadata
from app.cli.db import ensure_database  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, SessionLocal, engine, make_engine  # noqa: E402

# После подмены окружения кеш настроек не должен помнить рабочую базу
get_settings.cache_clear()
ensure_database(TEST_DATABASE_URL)

S01_DIR = FIXTURES_DIR / "S01"


def read_s01() -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(S01_DIR.glob("*.csv"))}


def _truncate() -> None:
    """Быстрая очистка между тестами: TRUNCATE всех таблиц, включая alembic_version тестов схемы."""
    existing = set(inspect(engine).get_table_names())
    names = [table.name for table in Base.metadata.sorted_tables if table.name in existing]
    if "alembic_version" in existing:
        names.append("alembic_version")
    if not names:
        return
    listed = ", ".join(f'"{name}"' for name in names)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE TABLE {listed} RESTART IDENTITY CASCADE"))


@pytest.fixture(autouse=True)
def clean_db() -> Iterator[None]:
    """Каждый тест — с пустой схемой. create_all возвращает таблицы, удалённые тестом пустой БД."""
    Base.metadata.create_all(engine)
    _truncate()
    yield


@pytest.fixture
def session() -> Iterator:
    with SessionLocal() as s:
        yield s


@pytest.fixture
def client() -> Iterator:
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        yield c


def working_database_url() -> str:
    """URL рабочей базы: только для проверки, что тесты её не трогают."""
    return _working_url()


def table_counts(raw_url: str) -> dict[str, int]:
    """Снимок базы: таблицы и число строк. Нужен тесту, что рабочая база не изменилась."""
    target: Engine = make_engine(raw_url)
    try:
        with target.connect() as connection:
            names = sorted(inspect(connection).get_table_names())
            return {
                name: int(connection.execute(text(f'SELECT count(*) FROM "{name}"')).scalar_one()) for name in names
            }
    finally:
        target.dispose()


# Снимок рабочей базы берём при импорте conftest — до того, как выполнится хоть один тест
try:
    _WORKING_SNAPSHOT: dict[str, int] | None = table_counts(_working_url())
except Exception:
    _WORKING_SNAPSHOT = None


@pytest.fixture(scope="session")
def working_db_snapshot() -> dict[str, int] | None:
    """Состояние рабочей базы на старте прогона. None — базы нет или она недоступна."""
    return _WORKING_SNAPSHOT
