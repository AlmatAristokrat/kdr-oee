"""Чек-лист «стенд готов?»: `python -m app.cli.preflight`.

Тесты идут на временной БД conftest и без сети: сетевые проверки (реальный вызов модели и
коннект к RabbitMQ) в них подменены — команда проверяется как отчёт, а не как клиент сети.

`create_all` из conftest не пишет `alembic_version`, поэтому схему «на голове» тест помечает
вручную, тем же способом, что `tests/test_health.py`.
"""

import json
from pathlib import Path

import pytest
from sqlalchemy import text

from app.cli import preflight
from app.cli.migrate import head_revision
from app.config import get_settings
from app.db import SessionLocal, engine
from app.importer import import_path

S01_DIR = Path(__file__).parent / "fixtures" / "S01"


@pytest.fixture
def head_at_head():
    """Пометить схему головой миграций; вернуть ревизию. После теста таблицы снова нет."""
    head = head_revision()
    assert head, "каталог миграций должен содержать голову"
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL)"))
        connection.execute(text("DELETE FROM alembic_version"))
        connection.execute(text("INSERT INTO alembic_version (version_num) VALUES (:v)"), {"v": head})
    try:
        yield head
    finally:
        with engine.begin() as connection:
            connection.execute(text("DROP TABLE IF EXISTS alembic_version"))


def _load_s01() -> None:
    with SessionLocal() as session:
        import_path(session, str(S01_DIR))


def _rows() -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table: int(connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one())
            for table in ("shifts", "state_intervals", "machine_messages", "master_notes")
        }


def test_healthy_stand_reports_ok(capsys, head_at_head) -> None:
    """Здоровая площадка: критичные строки ✓, предупреждение только про непроверенную модель."""
    _load_s01()
    before = _rows()

    code = preflight.main([])
    out = capsys.readouterr().out

    assert code == 0
    for expected in (
        "✓ Конфигурация",
        "✓ База данных — SELECT 1",
        f"✓ Схема — ревизия {head_at_head} = голова",
        "✓ Данные смены",
        "смена S01 загружена",
        "✓ Брокер — не требуется (IN-PROCESS)",
    ):
        assert expected in out, out
    assert "! Модель" in out
    assert "вызов модели не проверен" in out
    assert "✗" not in out
    # Отчёт ничего не пишет: состояние базы до и после одно и то же
    assert _rows() == before
    assert before["shifts"] == 1


def test_warns_when_shift_not_loaded(capsys, head_at_head) -> None:
    """Пустая база — стенд жив, но экран смены пустой: предупреждение, код 0."""
    code = preflight.main([])
    out = capsys.readouterr().out

    assert code == 0
    assert "✓ Схема" in out
    assert "! Данные смены" in out
    assert "task seed" in out


def test_warns_but_does_not_fail_on_legacy_schema(capsys) -> None:
    """Таблицы есть, alembic_version нет — это состояние БД до миграций.

    При старте приложение штампует baseline (см. cli/migrate.py::upgrade_head), поэтому команда
    предупреждает, но не объявляет стенд нерабочим: иначе она блокировала бы живой стенд.
    """
    code = preflight.main([])
    out = capsys.readouterr().out

    assert code == 0
    assert "! Схема" in out
    assert "baseline" in out


def test_fails_on_empty_database(capsys) -> None:
    """Пустая база без таблиц — действительно критично: нужен `task migrate`."""
    from app.db import Base, make_engine

    engine = make_engine(get_settings().resolved_database_url)
    Base.metadata.drop_all(engine)
    engine.dispose()

    code = preflight.main([])
    out = capsys.readouterr().out

    assert code == 1
    assert "✗ Схема" in out
    assert "пустая" in out


def test_fails_when_db_unreachable(capsys, monkeypatch) -> None:
    """Каталога нет — соединение падает, и это критично; схема даже не проверяется."""
    broken = get_settings().model_copy(update={"database_url": "sqlite:////nonexistent-oee-dir/oee.db"})
    monkeypatch.setattr(preflight, "get_settings", lambda: broken)

    code = preflight.main([])
    out = capsys.readouterr().out

    assert code == 1
    assert "✗ База данных" in out
    assert "✗ Схема — не проверена" in out


def test_json_report_is_one_structure(capsys, head_at_head) -> None:
    """`--json` — та же информация для CI: статус, код возврата и список проверок."""
    _load_s01()

    code = preflight.main(["--json"])
    payload = json.loads(capsys.readouterr().out)

    assert payload["exit_code"] == code == 0
    assert payload["status"] == "warning"  # модель без --probe-llm не проверена
    assert payload["ready"] is True
    assert payload["version"]
    names = [check["name"] for check in payload["checks"]]
    assert names == ["Конфигурация", "База данных", "Схема", "Данные смены", "Модель", "Брокер"]
    states = {check["name"]: check["state"] for check in payload["checks"]}
    assert states["Схема"] == "ok"
    assert states["Модель"] == "warn"


def test_probe_llm_without_key_never_calls_network(capsys, monkeypatch, head_at_head) -> None:
    """Провайдер `none`: --probe-llm честно говорит «вызов невозможен» и в сеть не идёт."""
    called = []
    monkeypatch.setattr(preflight, "classify_stop", lambda *args, **kwargs: called.append(args))

    code = preflight.main(["--probe-llm"])
    out = capsys.readouterr().out

    assert code == 0
    assert called == []
    assert "! Модель" in out
    assert "вызов пропущен" in out


def test_probe_llm_reports_fallback_source(capsys, monkeypatch, head_at_head) -> None:
    """Ключ есть, но ответила не модель: категория и источник видны, время — в секундах."""

    class FakeResult:
        category = "поломка"
        source = "rules"

    monkeypatch.setattr(preflight, "llm_available", lambda settings: True)
    monkeypatch.setattr(preflight, "classify_stop", lambda ctx, settings: FakeResult())

    code = preflight.main(["--probe-llm"])
    out = capsys.readouterr().out

    assert code == 0
    assert "! Модель" in out
    assert "«поломка»" in out
    assert "источник rules" in out
    assert " с" in out  # время ответа печатается в секундах
    assert "ответила не модель" in out


def test_rabbitmq_missing_queue_is_warning(capsys, monkeypatch, head_at_head) -> None:
    """Шина настроена, брокер не отвечает: предупреждение, а не провал платформы."""
    settings = get_settings().model_copy(update={"event_bus": "rabbitmq"})
    monkeypatch.setattr(preflight, "get_settings", lambda: settings)
    monkeypatch.setattr(preflight, "_probe_broker", lambda url: (False, "нет соединения (ConnectionRefusedError)"))

    code = preflight.main([])
    out = capsys.readouterr().out

    assert code == 0
    assert "! Брокер" in out
    assert "нет соединения" in out


def test_postgres_password_masked() -> None:
    """Пароль в чек-лист не попадает: только драйвер, хост и база."""
    masked = preflight.mask_database_url("postgresql+psycopg://oee:s3cret@db:5432/oee")

    assert masked == "postgresql+psycopg://db:5432/oee"
    assert "s3cret" not in masked
    assert preflight.mask_database_url("sqlite:////tmp/x.db").startswith("sqlite:///")
