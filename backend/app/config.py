"""Настройки приложения из переменных окружения и файла .env в корне проекта."""

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic_settings import BaseSettings, SettingsConfigDict

# backend/app/config.py -> корень репозитория
PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Единый текст отказа от SQLite: его показывают и старт приложения, и служебный CLI.
SQLITE_ERROR = (
    "SQLite больше не поддерживается: задайте DATABASE_URL=postgresql+psycopg://"
    "пользователь:пароль@хост:5432/база (см. .env.example)"
)


def resolve_project_path(path: str | Path) -> Path:
    """Относительные пути считаем от корня проекта, а не от текущего каталога."""
    p = Path(path)
    return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # PostgreSQL — единственная СУБД проекта (docs/adr/0001). SQLite больше не поддерживается.
    database_url: str = "postgresql+psycopg://oee:oee@localhost:5432/oee"
    data_dir: str = "./data"
    plant_timezone: str = "Asia/Almaty"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Допуск на расхождение часов контроллера, минуты. Событие с временем раньше shift.start − допуск
    # или позже shift.end + допуск отклоняется (422): сбитые часы иначе молча испортили бы смену
    # (дырки в интервалах, простой на годы). Исключение — сводка ОТК: она приходит после конца смены.
    event_time_tolerance_min: int = 60

    llm_provider: Literal["none", "anthropic", "openai", "ollama"] = "none"
    llm_model: str = ""
    llm_timeout_s: float = 20.0
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    ollama_base_url: str = "http://localhost:11434/v1"

    # Резервный семантический классификатор, если LLM недоступен (OpenAI-совместимый /embeddings).
    embeddings_base_url: str = ""
    embeddings_api_key: str = ""
    embeddings_model: str = ""

    slow_cycle_ratio: float = 1.2

    # Шина событий: none — всё в процессе (демо), rabbitmq — приём и рассылка через брокер (docs/adr/0004)
    event_bus: Literal["none", "rabbitmq"] = "none"
    rabbitmq_url: str = "amqp://oee:oee@localhost:5672/"

    # Куда эмулятор шлёт события при POST /api/simulate. Пусто — берём адрес из запроса.
    # В контейнере запрос приходит через nginx, и localhost снаружи недоступен изнутри,
    # поэтому compose задаёт http://127.0.0.1:8000.
    simulation_url: str = ""

    # Схема создаётся миграциями при старте (демо, площадка). Тесты выключают это поле:
    # их схему готовит conftest в отдельной базе TEST_DATABASE_URL.
    auto_migrate: bool = True

    # Демо из коробки: если БД пустая, при старте грузится эталонная смена S01
    # (data/seed/S01 трекается в git) — чистый клон сразу показывает OEE 76 %.
    # Для пилота на реальных данных выключить: AUTO_IMPORT_ON_START=false.
    auto_import_on_start: bool = True
    auto_import_path: str = "data/seed/S01"

    # --- Эксплуатация на площадке ------------------------------------------------------------
    # Логи: одна JSON-строка на запись (щелкается в ELK/Loki без парсера) или обычный текст
    log_level: str = "INFO"
    log_json: bool = True

    # Ключ пишущих эндпоинтов. Пусто — защита выключена: демо и жюри работают без ключа,
    # а экран смены остаётся читаемым. На площадке задать и передавать X-API-Key.
    api_key: str = ""
    # Метка автора при заданном ключе: имя мастера из формы сохраняется как «Имя (метка)»,
    # без имени в журнале остаётся только метка. Метка показывает, откуда пришла запись; имя —
    # свободный текст и принимается на доверии
    api_key_author: str = "мастер"

    # Лимиты загрузки: тело запроса целиком и число строк в одном импорте (защита от OOM)
    max_upload_bytes: int = 20 * 1024 * 1024
    max_import_rows: int = 200_000

    @property
    def resolved_database_url(self) -> str:
        """URL подключения как есть: относительных путей у PostgreSQL нет."""
        return self.database_url

    @property
    def resolved_data_dir(self) -> Path:
        return resolve_project_path(self.data_dir)

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


def plant_tz() -> ZoneInfo:
    return ZoneInfo(get_settings().plant_timezone)


def to_plant_time(value: datetime) -> datetime:
    """Время в часовом поясе завода — так его видит мастер."""
    return value.astimezone(plant_tz())


def fmt_hm(value: datetime) -> str:
    """Короткий формат для сообщений: 09:40."""
    return to_plant_time(value).strftime("%H:%M")
