"""Эмулятор: ключ API уходит в заголовок, а кнопке «Play» — окружением дочернего процесса."""

import subprocess

import pytest
from fastapi.testclient import TestClient

from app import emulator
from app.config import get_settings


class _Response:
    status_code = 200
    text = ""

    def __init__(self, payload: dict) -> None:
        self._payload = payload

    def json(self) -> dict:
        return self._payload

    def raise_for_status(self) -> None:
        return None


class _Client:
    """Подмена httpx.Client: запоминает заголовки и не ходит в сеть."""

    last_headers: dict[str, str] = {}

    def __init__(self, **kwargs: object) -> None:
        _Client.last_headers = dict(kwargs.get("headers") or {})  # type: ignore[arg-type]

    def __enter__(self) -> "_Client":
        return self

    def __exit__(self, *_args: object) -> None:
        return None

    def post(self, url: str, **_kwargs: object) -> _Response:
        if url.endswith("/reset"):
            return _Response({"shift_id": "S01", "deleted": {}})
        return _Response({"live": {"current_state": "RUN", "produced": 0, "downtime_min": 0.0, "stops_count": 0}})


class _Process:
    stdout = iter(["эмулятор стартовал\n"])
    returncode = None

    def poll(self) -> None:
        return None


def test_cli_sends_api_key_header(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "shifts.csv").write_text(
        "machine_id,shift_id,product,start,end,planned_seconds,ideal_cycle_s,active_cavities,target_good\n"
        "TPA-01,S01,Корпус,2026-11-01T08:00:00+05:00,2026-11-01T16:00:00+05:00,27000,30,2,1500\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(emulator.httpx, "Client", _Client)

    code = emulator.main([str(tmp_path), "--url", "http://api", "--speed", "0", "--no-reset", "--api-key", "secret"])

    assert code == 0
    assert _Client.last_headers == {"X-API-Key": "secret"}


def test_spawn_passes_key_through_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    def fake_popen(args: list[str], **kwargs: object) -> _Process:
        captured["args"] = args
        captured["kwargs"] = kwargs
        return _Process()

    monkeypatch.setattr(emulator.subprocess, "Popen", fake_popen)
    emulator.spawn("S01", "http://api", 600, api_key="secret")

    env = captured["kwargs"]["env"]
    assert env["API_KEY"] == "secret"
    # Ключ не должен быть виден в ps: только окружение, не аргументы командной строки
    assert "--api-key" not in captured["args"]
    # Вывод дочернего процесса идёт в журнал, а не в /dev/null
    assert captured["kwargs"]["stdout"] is subprocess.PIPE
    assert captured["kwargs"]["stderr"] is subprocess.STDOUT


def test_simulate_passes_settings_key_to_child(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.api import events as events_api

    seen: dict = {}
    monkeypatch.setattr(
        events_api, "spawn", lambda *args, **kwargs: seen.update(args=args, kwargs=kwargs) or _Process()
    )
    monkeypatch.setattr(events_api, "_simulation", None)
    monkeypatch.setenv("API_KEY", "site-key")
    monkeypatch.setenv("SIMULATION_URL", "http://api")
    get_settings.cache_clear()
    try:
        resp = client.post("/api/simulate", headers={"X-API-Key": "site-key"})
    finally:
        get_settings.cache_clear()

    assert resp.status_code == 200, resp.text
    assert seen["kwargs"]["api_key"] == "site-key"
