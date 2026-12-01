"""Готовность стенда к демонстрации: `python -m app.cli.preflight [--json] [--probe-llm]`.

Один вопрос — «стенд готов?» — и один ответ вместо четырёх команд (`/api/live`, `/api/ready`,
`/api/health`, `compose ps`). Чек-лист печатается строками `✓/✗/! <название> — <факт>`:

    ✓ ok           — проверка пройдена
    ✗ fail         — критичный провал (2 и 3): без БД и схемы демонстрировать нечего
    ! warn         — некритичное: жить можно, но экран/модель/брокер поведут себя не так, как на слайде

Коды возврата: 0 — платформа жива (предупреждения допустимы), 1 — провал критичной проверки.

Команда ничего не пишет в БД и не меняет состояние. В сеть ходит только `--probe-llm` — один
реальный вызов классификации на заранее известной паре «сообщение станка / заметка мастера»:
без него «модель готова» означает лишь «ключ и модель заданы», а это не то же самое, что ответ.
"""

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from sqlalchemy import func, inspect, select, text
from sqlalchemy.engine import Engine, make_url

from app import __version__
from app.ai import classify_stop, llm_available, model_name
from app.ai.types import MessageInfo, NoteInfo, StopContext
from app.bus import QUEUE_INGEST
from app.cli.migrate import current_revision, head_revision
from app.config import PROJECT_ROOT, Settings, get_settings, resolve_project_path
from app.db import make_engine

# Эталонная смена кейса: её отсутствие в БД — пустой экран на сцене, а не ошибка платформы
SEED_SHIFT = "S01"
SEED_PATH = "data/seed/S01"

# Брокер: три секунды на коннект — на сцене ждать дольше нечего
BROKER_TIMEOUT_S = 3.0
# Заранее известная пара для --probe-llm: остановка «поломка», ответ модели сверять не нужно —
# важно, что она ответила и за сколько секунд
MACHINE_MESSAGE = "Зафиксировано падение давления в контуре"
MASTER_NOTE = "Устранили течь, после проверки запустились."

State = Literal["ok", "fail", "warn"]

SYMBOLS: dict[State, str] = {"ok": "✓", "fail": "✗", "warn": "!"}


@dataclass(frozen=True)
class Check:
    """Одна строка чек-листа. `critical` — провал, после которого стенд не показываем."""

    name: str
    fact: str
    state: State
    critical: bool = False
    details: dict[str, Any] = field(default_factory=dict)


def mask_database_url(url: str) -> str:
    """URL без секретов: на сцене экран видят зрители, пароль в чек-листе не нужен.

    SQLite печатаем как есть (там только путь), у сетевых СУБД оставляем драйвер, хост и базу.
    """
    if not url:
        return "не задан"
    try:
        parts = make_url(url)
    except Exception:
        return url.split("@")[-1]
    if parts.drivername.startswith("sqlite"):
        return url
    host = parts.host or "localhost"
    port = f":{parts.port}" if parts.port else ""
    database = f"/{parts.database}" if parts.database else ""
    return f"{parts.drivername}://{host}{port}{database}"


def _display(path: Path) -> str:
    """Путь для человека: внутри репозитория — относительный."""
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)


def _seed_candidates(settings: Settings) -> list[Path]:
    """Каталоги эталонной смены: настроенный автоимпорт и штатный путь кейса."""
    raw = [settings.auto_import_path, SEED_PATH]
    return [resolve_project_path(item) for item in raw if item]


# --- Проверки ---------------------------------------------------------------------------------


def check_config(settings: Settings) -> Check:
    if not settings.database_url:
        return Check("Конфигурация", "DATABASE_URL не задан — приложение поднимется на oee.db по умолчанию", "fail")
    # resolved_database_url — абсолютный путь к файлу SQLite: относительный ничего не говорит
    database = mask_database_url(settings.resolved_database_url)
    fact = f"настройки читаются, БД {database}, шина {settings.event_bus}"
    return Check("Конфигурация", fact, "ok", details={"database": database})


def check_database(engine: Engine | None, error: str | None = None) -> Check:
    if engine is None:
        return Check("База данных", f"движок не создан: {error}", "fail", critical=True)
    started = time.perf_counter()
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception as exc:
        return Check("База данных", f"{type(exc).__name__}: {_short(exc)}", "fail", critical=True)
    elapsed_ms = (time.perf_counter() - started) * 1000
    return Check("База данных", f"SELECT 1 за {elapsed_ms:.0f} мс", "ok", critical=True)


def check_schema(engine: Engine | None, db_ok: bool) -> Check:
    """Ревизия в БД против головы миграций — теми же хелперами, что `/api/ready`."""
    if not db_ok or engine is None:
        return Check("Схема", "не проверена: база недоступна", "fail", critical=True)
    try:
        revision = current_revision(engine)
        head = head_revision()
    except Exception as exc:
        return Check("Схема", f"ревизию не прочитать: {type(exc).__name__}", "fail", critical=True)
    if revision is None:
        # База, созданная до Alembic (`create_all` или импорт без миграций), приходит без
        # alembic_version — но `upgrade_head()` такие схемы штампует при старте (см. cli/migrate.py).
        # Поэтому это предупреждение, а не провал: иначе команда блокирует рабочий стенд.
        tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
        if tables:
            fact = f"таблиц {len(tables)}, alembic_version нет — при старте приложение поставит baseline {head}"
            return Check("Схема", fact, "warn", critical=False, details={"revision": None, "head": head})
        fact = f"база пустая (голова {head}) — нужен `task migrate` или старт приложения"
        return Check("Схема", fact, "fail", critical=True, details={"revision": None, "head": head})
    if revision != head:
        fact = f"ревизия {revision} отстаёт от головы {head} — нужен `task migrate`"
        return Check("Схема", fact, "fail", critical=True, details={"revision": revision, "head": head})
    return Check("Схема", f"ревизия {revision} = голова", "ok", critical=True, details={"revision": revision})


def check_seed(settings: Settings, engine: Engine | None, db_ok: bool) -> Check:
    """Файлы смены на диске и сама смена в БД: иначе экран смены пустой."""
    candidates = _seed_candidates(settings)
    seed_dir = next((path for path in candidates if path.is_dir()), None)
    files = len(list(seed_dir.glob("*.csv"))) if seed_dir else 0
    shift_rows = _shift_rows(engine) if db_ok and engine is not None else None

    if seed_dir is None:
        return Check(
            "Данные смены",
            f"{_display(candidates[0])} отсутствует — загружать нечего",
            "warn",
            details={"seed_dir": None, "shift_loaded": shift_rows},
        )
    details: dict[str, Any] = {"seed_dir": _display(seed_dir), "csv_files": files, "shift_loaded": shift_rows}
    on_disk = f"{_display(seed_dir)} на диске ({files} CSV)"
    if shift_rows is None:
        fact = f"{on_disk}, состояние смены {SEED_SHIFT} не проверено (схемы нет)"
        return Check("Данные смены", fact, "warn", details=details)
    if not shift_rows:
        fact = f"{on_disk}, смены {SEED_SHIFT} в БД нет — экран смены будет пустым (`task seed`)"
        return Check("Данные смены", fact, "warn", details=details)
    return Check("Данные смены", f"{on_disk}, смена {SEED_SHIFT} загружена", "ok", details=details)


def _shift_rows(engine: Engine) -> int | None:
    """Сколько смен `S01` в БД. None — таблиц нет (схема не применена)."""
    from app import models

    try:
        with engine.connect() as connection:
            return int(
                connection.execute(
                    select(func.count()).select_from(models.Shift).where(models.Shift.shift_id == SEED_SHIFT)
                ).scalar_one()
            )
    except Exception:
        return None


def check_llm(settings: Settings, probe: bool = False) -> Check:
    ready = llm_available(settings)
    provider = settings.llm_provider
    name = model_name(settings) or "—"
    if not probe:
        # Готовность провайдера — это ключ и имя модели; ответ модели проверяет только --probe-llm
        if not ready:
            fact = f"провайдер {provider}, вызов модели не проверен — классифицируют правила"
        else:
            fact = f"{provider} / {name}, вызов модели не проверен (--probe-llm)"
        return Check("Модель", fact, "warn", details={"provider": provider, "model": name, "ready": ready})

    if not ready:
        fact = f"провайдер {provider}, ключа или модели нет — вызов пропущен, классифицируют правила"
        return Check("Модель", fact, "warn", details={"provider": provider, "model": name, "ready": False})

    started = time.perf_counter()
    try:
        result = classify_stop(_probe_context(), settings)
    except Exception as exc:
        elapsed_s = round(time.perf_counter() - started, 1)
        fact = f"вызов модели сорвался: {type(exc).__name__} за {elapsed_s:.1f} с"
        return Check("Модель", fact, "warn", details={"provider": provider, "model": name, "elapsed_s": elapsed_s})
    elapsed_s = round(time.perf_counter() - started, 1)
    details: dict[str, Any] = {
        "provider": provider,
        "model": name,
        "category": result.category,
        "source": result.source,
        "elapsed_s": elapsed_s,
    }
    fact = f"{provider} / {name}: «{result.category}», источник {result.source}, {elapsed_s:.1f} с"
    if result.source != "llm":
        # Ключ есть, а ответила не модель: таймаут, отказ или невалидный ответ — тоже деградация
        return Check("Модель", f"{fact} — ответила не модель", "warn", details=details)
    return Check("Модель", fact, "ok", details=details)


def _probe_context() -> StopContext:
    """Заранее известная пара «сообщение станка / заметка мастера» — одна остановка без БД."""
    start = datetime(2025, 3, 4, 5, 10, tzinfo=UTC)
    end = datetime(2025, 3, 4, 5, 40, tzinfo=UTC)
    return StopContext(
        record_id="PREFLIGHT-S0",
        machine_id="PREFLIGHT",
        shift_id="PREFLIGHT",
        start=start,
        end=end,
        duration_s=(end - start).total_seconds(),
        messages=(MessageInfo(record_id="PREFLIGHT-M0", time=start, text=MACHINE_MESSAGE),),
        note=NoteInfo(record_id="PREFLIGHT-N0", start=start, end=end, text=MASTER_NOTE),
    )


def check_broker(settings: Settings) -> Check:
    """Шина нужна только в режиме rabbitmq: в IN-PROCESS демо от брокера не зависит."""
    if settings.event_bus != "rabbitmq":
        return Check("Брокер", "не требуется (IN-PROCESS)", "ok", details={"event_bus": settings.event_bus})
    ok, fact = _probe_broker(settings.rabbitmq_url)
    details: dict[str, Any] = {"event_bus": settings.event_bus, "queue": QUEUE_INGEST, "connected": ok}
    return Check("Брокер", fact, "ok" if ok else "warn", details=details)


async def _broker_probe(url: str) -> tuple[bool, str]:
    import aio_pika

    try:
        connection = await asyncio.wait_for(aio_pika.connect_robust(url), timeout=BROKER_TIMEOUT_S)
    except Exception as exc:
        return False, f"нет соединения ({type(exc).__name__}) — события пойдут в обход шины"
    try:
        async with connection:
            channel = await connection.channel()
            # passive: очередь только проверяем, создаёт её воркер
            queue = await channel.declare_queue(QUEUE_INGEST, passive=True)
            return True, f"RabbitMQ отвечает, очередь {queue.name} есть"
    except Exception as exc:
        return False, f"RabbitMQ отвечает, но очереди {QUEUE_INGEST} нет ({type(exc).__name__}) — не поднят воркер"


def _probe_broker(url: str) -> tuple[bool, str]:
    try:
        return asyncio.run(_broker_probe(url))
    except Exception as exc:  # брокер не поднят — это предупреждение, а не падение команды
        return False, f"проверка не удалась: {type(exc).__name__}"


def _short(exc: Exception) -> str:
    """Первое предложение сообщения: драйверы любят многострочные простыни."""
    message = str(exc).strip().splitlines()
    return message[0][:160] if message else exc.__class__.__name__


# --- Сборка отчёта ----------------------------------------------------------------------------


def run_checks(probe_llm: bool = False) -> list[Check]:
    try:
        settings = get_settings()
    except Exception as exc:
        return [Check("Конфигурация", f"настройки не читаются: {type(exc).__name__}", "fail")]

    checks = [check_config(settings)]

    engine: Engine | None = None
    engine_error: str | None = None
    try:
        engine = make_engine(settings.resolved_database_url)
    except Exception as exc:
        engine_error = type(exc).__name__

    db_check = check_database(engine, engine_error)
    checks.append(db_check)
    try:
        checks.append(check_schema(engine, db_check.state == "ok"))
        checks.append(check_seed(settings, engine, db_check.state == "ok"))
    finally:
        if engine is not None:
            engine.dispose()

    checks.append(check_llm(settings, probe=probe_llm))
    checks.append(check_broker(settings))
    return checks


def exit_code(checks: list[Check]) -> int:
    """1 — только критичные провалы; предупреждения стенд не отменяют."""
    return 1 if any(check.critical and check.state == "fail" for check in checks) else 0


def report(checks: list[Check], code: int) -> dict[str, Any]:
    """То же, что видно глазами, — одной структурой для CI и экрана эксплуатации."""
    warns = sum(1 for check in checks if check.state == "warn")
    return {
        "status": "failed" if code else ("warning" if warns else "ok"),
        "ready": code == 0,
        "exit_code": code,
        "warnings": warns,
        "version": __version__,
        "checks": [
            {
                "name": check.name,
                "state": check.state,
                "critical": check.critical,
                "fact": check.fact,
                "details": check.details,
            }
            for check in checks
        ],
    }


def print_report(checks: list[Check], code: int) -> None:
    for check in checks:
        print(f"{SYMBOLS[check.state]} {check.name} — {check.fact}")
    print()
    if code:
        failed = ", ".join(check.name.lower() for check in checks if check.critical and check.state == "fail")
        print(f"Стенд не готов: {failed}. Дальше: `task migrate`")
        return
    warns = [check.name.lower() for check in checks if check.state == "warn"]
    if warns:
        print(f"Стенд готов с оговорками: {', '.join(warns)}")
    else:
        print("Стенд готов: можно показывать")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli.preflight",
        description="Проверить готовность стенда к демонстрации (БД, схема, смена, модель, брокер)",
    )
    parser.add_argument("--json", action="store_true", help="та же информация одной JSON-структурой")
    parser.add_argument(
        "--probe-llm",
        action="store_true",
        help="сделать один реальный вызов модели — единственная проверка, которая ходит в сеть",
    )
    args = parser.parse_args(argv)

    checks = run_checks(probe_llm=args.probe_llm)
    code = exit_code(checks)
    if args.json:
        print(json.dumps(report(checks, code), ensure_ascii=False, indent=2))
    else:
        print_report(checks, code)
    return code


if __name__ == "__main__":
    sys.exit(main())
