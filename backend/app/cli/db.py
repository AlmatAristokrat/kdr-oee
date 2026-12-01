"""Служебные операции с PostgreSQL: готовность, создание и удаление базы, проверка миграций.

`task db-up` ждёт базу из `DATABASE_URL`, `task db-reset` пересоздаёт рабочую базу,
`task schema-check` применяет миграции на временной базе рядом с рабочей. SQLite не
поддерживается: администрирование идёт через служебную базу `postgres` того же сервера.
"""

import argparse
import os
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, Engine, make_url

from app.config import SQLITE_ERROR, get_settings


def _postgres_url(raw: str) -> URL:
    """Разобрать URL и убедиться, что это PostgreSQL с именем базы."""
    try:
        url = make_url(raw)
    except Exception as exc:
        raise SystemExit(f"DATABASE_URL не разбирается: {exc}") from exc
    if url.drivername.startswith("sqlite"):
        raise SystemExit(SQLITE_ERROR)
    if not url.drivername.startswith("postgresql"):
        raise SystemExit("Поддерживается только PostgreSQL: задайте DATABASE_URL=postgresql+psycopg://...")
    if not url.database:
        raise SystemExit("В DATABASE_URL не указано имя базы")
    return url


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


@contextmanager
def _admin_connection(url: URL) -> Iterator:
    """Соединение со служебной базой `postgres`: только оттуда можно CREATE/DROP DATABASE."""
    engine: Engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT", pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


def ensure_database(raw_url: str) -> bool:
    """Создать базу, если её нет. Возвращает True, если база создана."""
    url = _postgres_url(raw_url)
    database = url.database
    assert database is not None
    if database == "postgres":
        return False
    with _admin_connection(url) as connection:
        exists = connection.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": database}
        ).scalar()
        if exists:
            return False
        connection.execute(text(f"CREATE DATABASE {_quote(database)}"))
        return True


def drop_database(raw_url: str) -> None:
    """Удалить базу вместе с соединениями к ней. Служебную базу `postgres` не трогаем."""
    url = _postgres_url(raw_url)
    database = url.database
    assert database is not None
    if database == "postgres":
        raise SystemExit("Нельзя удалить служебную базу postgres")
    with _admin_connection(url) as connection:
        # Соединения из пулов приложения могли остаться: DROP DATABASE иначе не пройдёт
        connection.execute(
            text(
                "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                "WHERE datname = :name AND pid <> pg_backend_pid()"
            ),
            {"name": database},
        )
        connection.execute(text(f"DROP DATABASE IF EXISTS {_quote(database)}"))


def temporary_url(base_url: str, prefix: str) -> str:
    """URL временной базы рядом с основной: `oee_schema_1a2b3c4d`."""
    url = _postgres_url(base_url)
    return url.set(database=f"{prefix}{uuid.uuid4().hex[:8]}").render_as_string(hide_password=False)


def wait_until_ready(raw_url: str, timeout: float) -> bool:
    """Ждать `SELECT 1` не дольше timeout секунд. False — не дождались."""
    url = _postgres_url(raw_url)
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while True:
        engine = create_engine(url, pool_pre_ping=True)
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return True
        except Exception as exc:  # база ещё поднимается или порт закрыт
            last_error = exc
        finally:
            engine.dispose()
        if time.monotonic() >= deadline:
            print(f"PostgreSQL не ответил за {timeout:.0f} с: {type(last_error).__name__}", file=sys.stderr)
            return False
        time.sleep(0.5)


def schema_check() -> None:
    """Применить миграции на временной базе и сверить модели; база удаляется в любом случае."""
    base_url = get_settings().database_url
    temp_url = temporary_url(base_url, "oee_schema_")
    ensure_database(temp_url)
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = temp_url
    get_settings.cache_clear()
    try:
        # Импорт внутри: app.db читает DATABASE_URL при импорте, а он должен указывать на временную базу
        from app.cli.migrate import check, upgrade

        upgrade("head")
        check()
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous
        get_settings.cache_clear()
        try:
            drop_database(temp_url)
        except Exception as exc:  # не маскируем исходную ошибку миграций
            print(f"Временную базу удалить не удалось: {type(exc).__name__}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli.db", description="Служебные операции с PostgreSQL")
    commands = parser.add_subparsers(dest="command", required=True)

    wait = commands.add_parser("wait", help="ждать готовности базы из DATABASE_URL")
    wait.add_argument("--timeout", type=float, default=60.0, help="сколько секунд ждать (по умолчанию 60)")
    commands.add_parser("reset", help="удалить и создать заново рабочую базу из DATABASE_URL")
    commands.add_parser("schema-check", help="применить миграции на временной базе и сверить модели")

    args = parser.parse_args(argv)
    if args.command == "wait":
        if not wait_until_ready(get_settings().database_url, args.timeout):
            return 1
        print("PostgreSQL отвечает")
    elif args.command == "reset":
        base_url = get_settings().database_url
        drop_database(base_url)
        ensure_database(base_url)
        print("Рабочая база удалена и создана заново")
    else:
        schema_check()
        print("Миграции применяются на чистой базе, модели им соответствуют")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
