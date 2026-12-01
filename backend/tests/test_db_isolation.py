"""Изоляция тестов: приложение ходит только в TEST_DATABASE_URL, рабочая база не меняется.

Это регрессия на настоящий баг: `task test` создавал таблицы в рабочей базе, после чего
`task migrate` падал на «table already exists». conftest подменяет DATABASE_URL до импорта
приложения, поэтому здесь проверяются и движок, и фактическое состояние рабочей базы.
"""

import pytest
from sqlalchemy.engine import make_url

from app.db import engine
from tests.conftest import TEST_DATABASE_URL, table_counts, working_database_url


def test_app_engine_points_to_test_database() -> None:
    assert make_url(str(engine.url)).database == make_url(TEST_DATABASE_URL).database


def test_working_database_is_untouched(working_db_snapshot: dict[str, int] | None) -> None:
    working_url = working_database_url()
    if working_db_snapshot is None or not working_url:
        pytest.skip("рабочая база недоступна или не задана — сравнивать нечего")
    assert table_counts(working_url) == working_db_snapshot
