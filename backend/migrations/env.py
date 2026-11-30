"""Окружение Alembic: URL из настроек приложения, метаданные из моделей.

Два отступления от шаблона, оба нужны для перехода SQLite → PostgreSQL без правок кода:
- `render_item` печатает `app.models.UTCDateTime()` вместо внутренностей TypeDecorator,
  иначе автогенерация теряет тип времени и миграция расходится с моделями;
- `compare_type=True` — чтобы `alembic check` ловил изменения типов, а не только таблиц.
"""

from logging.config import fileConfig

from alembic import context

from app import models  # noqa: F401 — регистрирует таблицы в Base.metadata
from app.config import get_settings
from app.db import Base, make_engine
from app.models import UTCDateTime

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def database_url() -> str:
    """Единственный источник истины по подключению — настройки приложения."""
    return get_settings().resolved_database_url


def render_item(type_: str, obj: object, _autogen_context: object) -> str | bool:
    if type_ == "type" and isinstance(obj, UTCDateTime):
        return "app.models.UTCDateTime()"
    return False


def run_migrations_offline() -> None:
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_item=render_item,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = make_engine(database_url())
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_item=render_item,
            compare_type=True,
            # SQLite не умеет ALTER COLUMN — будущие миграции делаются через batch
            render_as_batch=engine.dialect.name == "sqlite",
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
