"""Миграции схемы: `python -m app.cli.migrate {upgrade,downgrade,check,current}`.

Alembic — единственный способ менять схему на площадке. Приложение применяет `upgrade head`
при старте, если `AUTO_MIGRATE=true` (по умолчанию); тесты ставят `AUTO_MIGRATE=false` и создают
схему через `Base.metadata.create_all`, чтобы 94 теста не платили за миграции.

`check` — это `alembic check`: падает, если модели разошлись с миграциями. Именно он держит
SQLite и PostgreSQL в одном состоянии.
"""

import argparse
import logging

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

from app.config import PROJECT_ROOT, get_settings
from app.db import make_engine

log = logging.getLogger(__name__)

BACKEND_DIR = PROJECT_ROOT / "backend"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"


def alembic_config() -> Config:
    config = Config(str(ALEMBIC_INI))
    # Запуск из любого каталога: путь к миграциям задаём абсолютным, а не относительно cwd
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def upgrade(revision: str = "head") -> None:
    command.upgrade(alembic_config(), revision)


def upgrade_head() -> None:
    """Применить все миграции — вызывается из lifespan приложения.

    База, созданная до Alembic (`create_all` работал и раньше), приходит без `alembic_version`,
    и `upgrade` падает на «table already exists». Поэтому такую схему сначала помечаем
    baseline-ревизией и только потом доводим до head.
    """
    config = alembic_config()
    engine = make_engine(get_settings().resolved_database_url)
    try:
        with engine.connect() as connection:
            tables = set(inspect(connection).get_table_names())
    finally:
        engine.dispose()

    legacy = bool(tables - {"alembic_version"}) and "alembic_version" not in tables
    if legacy:
        base = ScriptDirectory.from_config(config).get_base()
        log.warning("Схема есть, alembic_version отсутствует — ставлю baseline %s", base)
        command.stamp(config, base)
    command.upgrade(config, "head")


def downgrade(revision: str = "-1") -> None:
    command.downgrade(alembic_config(), revision)


def check() -> None:
    command.check(alembic_config())


def head_revision() -> str | None:
    """Ревизия-голова из каталога миграций — то, что должно стоять в БД."""
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(reuse: Engine | None = None) -> str | None:
    """Ревизия, записанная в БД (`alembic_version`); None — миграции не применялись.

    `reuse` — готовый движок (его передаёт `/api/ready`, чтобы не создавать пул на каждый опрос),
    иначе движок по `DATABASE_URL`. Используется `/api/ready`: схему от старого `create_all` видно именно так.
    """
    engine = reuse or make_engine(get_settings().resolved_database_url)
    try:
        with engine.connect() as connection:
            return MigrationContext.configure(connection).get_current_revision()
    finally:
        if reuse is None:
            engine.dispose()


def current() -> None:
    command.current(alembic_config())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli.migrate", description="Миграции схемы (Alembic)")
    commands = parser.add_subparsers(dest="command", required=True)

    up = commands.add_parser("upgrade", help="применить миграции (по умолчанию до head)")
    up.add_argument("revision", nargs="?", default="head")
    down = commands.add_parser("downgrade", help="откатить миграции (по умолчанию на одну)")
    down.add_argument("revision", nargs="?", default="-1")
    commands.add_parser("check", help="проверить, что модели и миграции не разошлись")
    commands.add_parser("current", help="показать текущую ревизию")

    args = parser.parse_args(argv)
    if args.command == "upgrade":
        upgrade(args.revision)
    elif args.command == "downgrade":
        downgrade(args.revision)
    elif args.command == "check":
        check()
        print("Модели и миграции совпадают")
    else:
        current()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
