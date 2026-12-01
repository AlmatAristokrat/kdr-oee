"""Подключение к БД. URL берётся из настроек: PostgreSQL — единственная СУБД проекта."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import SQLITE_ERROR, get_settings


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    """Движок PostgreSQL. SQLite отклоняем с понятной ошибкой, а не падаем на PRAGMA/диалекте."""
    if url.startswith("sqlite"):
        raise ValueError(SQLITE_ERROR)
    return create_engine(url, pool_pre_ping=True)


engine = make_engine(get_settings().resolved_database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """Зависимость FastAPI: одна сессия на запрос."""
    with SessionLocal() as session:
        yield session
