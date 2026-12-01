"""Разбор строк CSV: обязательные колонки, типы, время со смещением, дубли ключей.

Ошибки накапливаются в списке `ImportIssue`; запись в БД начинается только если он пуст.
"""

import csv
import io
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app import models
from app.config import fmt_hm
from app.importer.errors import ImportIssue

STATES = ("RUN", "STOP", "BREAK", "NO_SIGNAL")
QUALITY_SCOPES = ("whole_shift", "observed_cycles_only")


# --- Разбор строк -------------------------------------------------------------------------------


class _Row:
    """Обёртка над строкой CSV: типизированное чтение полей с накоплением ошибок."""

    def __init__(self, raw: dict[str, str | None], file: str, line: int, errors: list[ImportIssue]) -> None:
        self._raw = raw
        self._file = file
        self.line = line
        self._errors = errors
        self.failed = False

    def error(self, code: str, message: str) -> None:
        self.failed = True
        self._errors.append(
            ImportIssue(
                code=code,
                message=message,
                file=self._file,
                row=self.line,
                machine_id=(self._raw.get("machine_id") or None),
                shift_id=(self._raw.get("shift_id") or None),
            )
        )

    def text(self, col: str) -> str:
        value = (self._raw.get(col) or "").strip()
        if not value:
            self.error("empty_value", f"Пустое значение в колонке {col}")
        return value

    def dt(self, col: str) -> datetime:
        value = self.text(col)
        if not value:
            return datetime.min
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            self.error("bad_datetime", f"{col}: «{value}» — не время ISO 8601")
            return datetime.min
        if parsed.tzinfo is None:
            self.error(
                "naive_datetime", f"{col}: «{value}» — нет смещения часового пояса (ожидается, например, +05:00)"
            )
        return parsed

    def int_(self, col: str, min_value: int | None = None) -> int:
        value = self.text(col)
        if not value:
            return 0
        try:
            number = int(value)
        except ValueError:
            self.error("bad_number", f"{col}: «{value}» — ожидается целое число")
            return 0
        if min_value is not None and number < min_value:
            self.error("out_of_range", f"{col}: {number} — должно быть не меньше {min_value}")
        return number

    def positive_float(self, col: str) -> float:
        value = self.text(col)
        if not value:
            return 0.0
        try:
            number = float(value)
        except ValueError:
            self.error("bad_number", f"{col}: «{value}» — ожидается число")
            return 0.0
        if number <= 0:
            self.error("out_of_range", f"{col}: {number} — должно быть больше нуля")
        return number

    def choice(self, col: str, options: Sequence[str]) -> str:
        value = self.text(col)
        if value and value not in options:
            self.error("bad_value", f"{col}: «{value}» — допустимо: {', '.join(options)}")
        return value

    def interval(self, start_col: str = "start", end_col: str = "end") -> tuple[datetime, datetime]:
        start, end = self.dt(start_col), self.dt(end_col)
        if not self.failed and end <= start:
            self.error("end_not_after_start", f"end ({fmt_hm(end)}) должен быть позже start ({fmt_hm(start)})")
        return start, end


def _parse_shift(r: _Row) -> dict[str, Any]:
    start, end = r.interval()
    return {
        "machine_id": r.text("machine_id"),
        "shift_id": r.text("shift_id"),
        "product": r.text("product"),
        "start": start,
        "end": end,
        "planned_seconds": r.int_("planned_seconds", min_value=1),
        "ideal_cycle_s": r.positive_float("ideal_cycle_s"),
        "active_cavities": r.int_("active_cavities", min_value=1),
        "target_good": r.int_("target_good", min_value=0),
    }


def _parse_break(r: _Row) -> dict[str, Any]:
    start, end = r.interval()
    return {"machine_id": r.text("machine_id"), "shift_id": r.text("shift_id"), "start": start, "end": end}


def _parse_state(r: _Row) -> dict[str, Any]:
    start, end = r.interval()
    return {
        "record_id": r.text("record_id"),
        "machine_id": r.text("machine_id"),
        "shift_id": r.text("shift_id"),
        "start": start,
        "end": end,
        "state": r.choice("state", STATES),
    }


def _parse_message(r: _Row) -> dict[str, Any]:
    return {
        "record_id": r.text("record_id"),
        "machine_id": r.text("machine_id"),
        "shift_id": r.text("shift_id"),
        "time": r.dt("time"),
        "text": r.text("message"),
    }


def _parse_note(r: _Row) -> dict[str, Any]:
    start, end = r.interval()
    return {
        "record_id": r.text("record_id"),
        "machine_id": r.text("machine_id"),
        "shift_id": r.text("shift_id"),
        "start": start,
        "end": end,
        "text": r.text("comment"),
        # Источник не приходит из CSV: заметка из файла — импортированная (source в колонках не нужен)
        "source": "import",
    }


def _parse_quality(r: _Row) -> dict[str, Any]:
    produced = r.int_("produced", min_value=0)
    rejected = r.int_("rejected", min_value=0)
    if not r.failed and rejected > produced:
        r.error("rejected_gt_produced", f"Брак ({rejected}) больше выпуска ({produced})")
    return {
        "machine_id": r.text("machine_id"),
        "shift_id": r.text("shift_id"),
        "scope": r.choice("scope", QUALITY_SCOPES),
        "produced": produced,
        "rejected": rejected,
    }


def _parse_cycle(r: _Row) -> dict[str, Any]:
    return {
        "machine_id": r.text("machine_id"),
        "shift_id": r.text("shift_id"),
        "cycle_no": r.int_("cycle_no", min_value=1),
        "end": r.dt("end"),
        "duration_s": r.positive_float("duration_s"),
        "produced": r.int_("produced", min_value=0),
    }


@dataclass(frozen=True)
class FileSpec:
    kind: str
    model: type[models.Base]
    columns: tuple[str, ...]
    key: tuple[str, ...]
    parse: Callable[[_Row], dict[str, Any]]

    @property
    def filename(self) -> str:
        return f"{self.kind}.csv"


# Порядок важен: сначала смены, потом всё, что на них ссылается
FILE_SPECS: dict[str, FileSpec] = {
    spec.kind: spec
    for spec in (
        FileSpec(
            "shifts",
            models.Shift,
            (
                "machine_id",
                "shift_id",
                "product",
                "start",
                "end",
                "planned_seconds",
                "ideal_cycle_s",
                "active_cavities",
                "target_good",
            ),
            ("machine_id", "shift_id"),
            _parse_shift,
        ),
        FileSpec(
            "planned_breaks",
            models.PlannedBreak,
            ("machine_id", "shift_id", "start", "end"),
            ("machine_id", "shift_id", "start"),
            _parse_break,
        ),
        FileSpec(
            "states",
            models.StateInterval,
            ("machine_id", "shift_id", "record_id", "start", "end", "state"),
            ("record_id",),
            _parse_state,
        ),
        FileSpec(
            "messages",
            models.MachineMessage,
            ("machine_id", "shift_id", "record_id", "time", "message"),
            ("record_id",),
            _parse_message,
        ),
        FileSpec(
            "notes",
            models.MasterNote,
            ("machine_id", "shift_id", "record_id", "start", "end", "comment"),
            ("record_id",),
            _parse_note,
        ),
        FileSpec(
            "quality",
            models.QualityReport,
            ("machine_id", "shift_id", "scope", "produced", "rejected"),
            ("machine_id", "shift_id"),
            _parse_quality,
        ),
        FileSpec(
            "cycles",
            models.Cycle,
            ("machine_id", "shift_id", "cycle_no", "end", "duration_s", "produced"),
            ("machine_id", "shift_id", "cycle_no"),
            _parse_cycle,
        ),
    )
}
_SPEC_BY_FILENAME = {spec.filename: spec for spec in FILE_SPECS.values()}


def _parse_file(spec: FileSpec, content: bytes, errors: list[ImportIssue]) -> list[dict[str, Any]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        errors.append(ImportIssue("bad_encoding", "Файл не в кодировке UTF-8", file=spec.filename))
        return []

    reader = csv.DictReader(io.StringIO(text, newline=""))
    header = [h.strip() for h in (reader.fieldnames or [])]
    reader.fieldnames = header
    missing = [c for c in spec.columns if c not in header]
    if missing:
        errors.append(
            ImportIssue("missing_columns", f"Нет обязательных колонок: {', '.join(missing)}", file=spec.filename)
        )
        return []

    rows: list[dict[str, Any]] = []
    seen_keys: dict[tuple, int] = {}
    for raw in reader:
        if not any((v or "").strip() for v in raw.values() if isinstance(v, str)):
            continue  # пустые строки в конце файла
        row = _Row(raw, spec.filename, reader.line_num, errors)
        parsed = spec.parse(row)
        if row.failed:
            continue
        key = tuple(parsed[c] for c in spec.key)
        if key in seen_keys:
            row.error("duplicate_key", f"Повтор ключа {', '.join(map(str, key))} (уже был в строке {seen_keys[key]})")
            continue
        seen_keys[key] = row.line
        rows.append(parsed)
    return rows
