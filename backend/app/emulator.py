"""Эмулятор одного ТПА: воспроизводит смену из CSV в ускоренном времени и шлёт события в OEE-систему.

    python -m app.emulator data/basic/S01 --speed 600          # 8-часовая смена за ~48 с
    python -m app.emulator data/basic/S01 --speed 0            # без пауз (проверка)

Перед прогоном эмулятор загружает сменное задание (shifts.csv, planned_breaks.csv) и очищает
факты смены (POST /api/shifts/{id}/reset), затем шлёт события по одному в порядке возникновения.
Формат событий — в API.md, раздел «Эмулятор».
"""

import argparse
import csv
import io
import logging
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import IO, Any

import httpx

from app.config import get_settings, resolve_project_path
from app.events import EVENT_ORDER

log = logging.getLogger(__name__)

PLAN_FILES = ("shifts.csv", "planned_breaks.csv")


def _rows(directory: Path, name: str) -> list[dict[str, str]]:
    path = directory / name
    if not path.exists():
        return []
    return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))


def build_events(directory: Path) -> list[dict[str, Any]]:
    """События смены в порядке возникновения (при равном времени — по EVENT_ORDER)."""
    events: list[dict[str, Any]] = []

    def add(kind: str, row: dict[str, str], at: str, payload: dict[str, Any]) -> None:
        events.append(
            {"type": kind, "machine_id": row["machine_id"], "shift_id": row["shift_id"], "time": at, "payload": payload}
        )

    for r in _rows(directory, "states.csv"):
        add("state", r, r["start"], {"record_id": r["record_id"], "state": r["state"]})
    for r in _rows(directory, "cycles.csv"):
        add(
            "cycle",
            r,
            r["end"],
            {"cycle_no": int(r["cycle_no"]), "duration_s": float(r["duration_s"]), "produced": int(r["produced"])},
        )
    for r in _rows(directory, "messages.csv"):
        add("message", r, r["time"], {"record_id": r["record_id"], "message": r["message"]})
    for r in _rows(directory, "notes.csv"):
        # мастер записывает заметку, когда остановка уже разобрана, — событие в момент end
        add(
            "note",
            r,
            r["end"],
            {"record_id": r["record_id"], "start": r["start"], "end": r["end"], "comment": r["comment"]},
        )
    for shift in _rows(directory, "shifts.csv"):
        add("state", shift, shift["end"], {"state": "END"})
        for q in _rows(directory, "quality.csv"):
            if (q["machine_id"], q["shift_id"]) == (shift["machine_id"], shift["shift_id"]):
                add(
                    "quality",
                    q,
                    shift["end"],
                    {"scope": q["scope"], "produced": int(q["produced"]), "rejected": int(q["rejected"])},
                )

    # END закрывает смену после последнего цикла, но до сводки качества
    def sort_key(e: dict[str, Any]) -> tuple:
        rank = EVENT_ORDER[e["type"]]
        if e["type"] == "state" and e["payload"]["state"] == "END":
            rank = EVENT_ORDER["note"] + 0.5
        return datetime.fromisoformat(e["time"]), rank

    return sorted(events, key=sort_key)


def prepare(client: httpx.Client, directory: Path) -> list[str]:
    """Загрузить сменное задание и очистить факты смен — чистый прогон."""
    files = [
        ("files", (name, (directory / name).read_bytes(), "text/csv"))
        for name in PLAN_FILES
        if (directory / name).exists()
    ]
    resp = client.post("/api/import", params={"classify": "false"}, files=files)
    resp.raise_for_status()
    shifts = resp.json()["shifts"]
    for shift_id in shifts:
        client.post(f"/api/shifts/{shift_id}/reset").raise_for_status()
    return shifts


def run(client: httpx.Client, directory: Path, speed: float, reset: bool = True, verbose: bool = True) -> dict:
    if reset:
        prepare(client, directory)
    events = build_events(directory)
    previous: datetime | None = None
    live: dict = {}
    for i, event in enumerate(events, start=1):
        at = datetime.fromisoformat(event["time"])
        if speed > 0 and previous is not None:
            time.sleep(max(0.0, (at - previous).total_seconds() / speed))
        previous = at
        resp = client.post("/api/events", json=event)
        if resp.status_code != 200:
            raise RuntimeError(f"Событие {i} ({event['type']} {event['time']}) отклонено: {resp.text}")
        live = resp.json()["live"]
        if verbose and event["type"] != "cycle":
            label = event["payload"].get("record_id") or event["payload"].get("state", "")
            print(
                f"{at:%H:%M:%S} {event['type']:<8} {label}"
                f" → состояние {live['current_state']}, выпуск {live['produced']},"
                f" простой {live['downtime_min']:.0f} мин"
            )
    return live


def _relay_output(stream: IO[str]) -> None:
    """Вывод дочернего эмулятора — в журнал API: иначе ошибки кнопки «Play» исчезают."""
    for line in stream:
        log.info("эмулятор: %s", line.rstrip())


def spawn(shift_id: str, base_url: str, speed: float, api_key: str | None = None) -> subprocess.Popen:
    """Запустить эмулятор отдельным процессом — кнопка «Play» на экране смены.

    Тот же код, что и в CLI: не нужен второй путь публикации событий, и работает при любом
    `EVENT_BUS` — события уйдут в брокер так же, как от реального шлюза. Ключ API передаётся
    окружением, а не аргументом: аргументы видны в `ps` любому пользователю процесса.
    """
    directory = resolve_project_path(f"data/seed/{shift_id}")
    if not directory.is_dir():
        raise FileNotFoundError(f"Нет набора {directory}")
    env = os.environ.copy()
    if api_key:
        env["API_KEY"] = api_key
    process = subprocess.Popen(
        [sys.executable, "-m", "app.emulator", str(directory), "--url", base_url, "--speed", str(speed)],
        cwd=resolve_project_path("backend"),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if process.stdout is not None:
        threading.Thread(target=_relay_output, args=(process.stdout,), daemon=True).start()
    return process


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.emulator", description="Эмулятор ТПА")
    parser.add_argument("directory", help="каталог смены с CSV, например data/basic/S01")
    parser.add_argument("--url", default="http://localhost:8000", help="адрес OEE-системы")
    parser.add_argument("--speed", type=float, default=600, help="ускорение времени (0 — без пауз)")
    parser.add_argument("--no-reset", action="store_true", help="не очищать факты смены перед прогоном")
    parser.add_argument("--api-key", default=None, help="ключ X-API-Key; по умолчанию API_KEY из настроек")
    args = parser.parse_args(argv)

    directory = Path(args.directory)
    if not directory.exists():
        directory = resolve_project_path(args.directory)
    api_key = args.api_key if args.api_key is not None else get_settings().api_key
    headers = {"X-API-Key": api_key} if api_key else {}
    with httpx.Client(base_url=args.url, timeout=30, headers=headers) as client:
        live = run(client, directory, args.speed, reset=not args.no_reset)
    print(
        f"Готово: выпуск {live.get('produced')}, простой {live.get('downtime_min', 0):.0f} мин, "
        f"остановок {live.get('stops_count')}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
