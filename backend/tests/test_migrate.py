"""Миграции: upgrade_head не штампует вслепую чужую схему без alembic_version."""

import pytest
from sqlalchemy import text

from app.cli import db as db_cli
from app.cli import migrate as migrate_cli
from app.config import Settings
from app.db import make_engine


def test_upgrade_head_refuses_schema_without_alembic_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """Таблицы есть, alembic_version нет — это не повод ставить baseline: нужна понятная ошибка."""
    temp_url = db_cli.temporary_url(Settings().database_url, "oee_test_legacy_")
    db_cli.ensure_database(temp_url)
    try:
        engine = make_engine(temp_url)
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE legacy_marker (x integer)"))
        engine.dispose()

        monkeypatch.setattr(migrate_cli, "get_settings", lambda: Settings(database_url=temp_url))
        with pytest.raises(RuntimeError, match="alembic_version"):
            migrate_cli.upgrade_head()
    finally:
        db_cli.drop_database(temp_url)
