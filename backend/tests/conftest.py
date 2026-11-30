"""Общие фикстуры. Тесты работают на отдельной временной БД и не трогают oee.db."""

import os
import tempfile
from collections.abc import Iterator
from pathlib import Path

# Переменные окружения должны быть заданы до первого импорта app.* (engine создаётся при импорте)
_TMP_DIR = Path(tempfile.mkdtemp(prefix="oee-tests-"))
FIXTURES_DIR = Path(__file__).parent / "fixtures"
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TMP_DIR / 'test.db'}")
os.environ["DATA_DIR"] = str(FIXTURES_DIR)
os.environ["LLM_PROVIDER"] = "none"
os.environ["AUTO_IMPORT_ON_START"] = "false"
# Схема в тестах — через create_all: быстро и не требует ревизий на каждый тест
os.environ["AUTO_MIGRATE"] = "false"
# Логи в тестах — обычный текст без DEBUG-шума; отдельный тест включает JSON в свой буфер
os.environ["LOG_LEVEL"] = "WARNING"
os.environ["LOG_JSON"] = "false"
# Ключ выключен по умолчанию (как в демо); тест защиты ставит его сам через monkeypatch
os.environ["API_KEY"] = ""

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import Base, SessionLocal, engine, init_db  # noqa: E402

S01_DIR = FIXTURES_DIR / "S01"


def read_s01() -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in sorted(S01_DIR.glob("*.csv"))}


@pytest.fixture(autouse=True)
def clean_db() -> Iterator[None]:
    """Каждый тест — с пустой схемой."""
    Base.metadata.drop_all(engine)
    init_db()
    yield


@pytest.fixture
def session() -> Iterator[Session]:
    with SessionLocal() as s:
        yield s


@pytest.fixture
def client() -> Iterator[TestClient]:
    from app.main import app

    with TestClient(app) as c:
        yield c
