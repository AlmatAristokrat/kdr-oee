"""Импорт CSV с валидацией и идемпотентным upsert.

Порядок работы:
1. Разбор файлов: обязательные колонки, типы, время со смещением, end > start, дубли ключей.
   Любая ошибка — импорт отклоняется целиком, в БД ничего не пишется.
2. Запись в одной транзакции: upsert по естественным ключам (повторная загрузка не дублирует).
3. Проверка согласованности каждой затронутой смены по итоговому состоянию БД
   (пересечения интервалов states — ошибка и откат; остальное — предупреждения).

CLI:
    python -m app.importer data/basic/S01
    python -m app.importer data/advanced
"""

import argparse
import csv
import io
import itertools
import sys
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, insert, select, tuple_, update
from sqlalchemy.orm import Session

from app import models
from app.config import PROJECT_ROOT, fmt_hm, get_settings, resolve_project_path
from app.matching import unmatched_messages, unmatched_notes

STATES = ("RUN", "STOP", "BREAK", "NO_SIGNAL")
QUALITY_SCOPES = ("whole_shift", "observed_cycles_only")

# Допуск при сверке длительностей (секунды)
_TOLERANCE_S = 1.0


# --- Результаты и ошибки ------------------------------------------------------------------------


@dataclass
class ImportIssue:
    """Ошибка или предупреждение импорта — в виде, пригодном для показа пользователю."""

    code: str
    message: str
    file: str | None = None
    row: int | None = None  # номер строки в файле, заголовок — строка 1
    machine_id: str | None = None
    shift_id: str | None = None


class ImportValidationError(Exception):
    """Данные не прошли проверку; транзакция откатана."""

    def __init__(self, errors: list[ImportIssue]) -> None:
        self.errors = errors
        super().__init__(f"Импорт отклонён: найдено ошибок — {len(errors)}, данные не записаны")


class ImportSourceError(Exception):
    """Источник не найден или недоступен (путь, набор файлов)."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        self.status_code = status_code
        super().__init__(message)


@dataclass
class TableStats:
    rows: int = 0
    inserted: int = 0
    updated: int = 0


@dataclass
class ImportResult:
    source: str
    shifts: list[str]
    files: dict[str, TableStats]
    warnings: list[ImportIssue] = field(default_factory=list)
    run_id: int | None = None
    shift_keys: set[tuple[str, str]] = field(default_factory=set)  # (machine_id, shift_id)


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


# --- Запись в БД --------------------------------------------------------------------------------


def _chunks(items: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def _upsert(session: Session, spec: FileSpec, rows: list[dict[str, Any]]) -> TableStats:
    """Вставка новых и обновление существующих строк по ключу spec.key."""
    model = spec.model
    keys = [tuple(r[c] for c in spec.key) for r in rows]
    existing: set[tuple] = set()

    if spec.key == ("record_id",):
        ids = [k[0] for k in keys]
        for chunk in _chunks(ids, 500):
            stmt = select(model.record_id).where(model.record_id.in_(chunk))
            existing.update((rid,) for rid in session.scalars(stmt))
    else:
        key_columns = [getattr(model, c) for c in spec.key]
        pairs = sorted({(r["machine_id"], r["shift_id"]) for r in rows})
        for chunk in _chunks(pairs, 200):
            stmt = select(*key_columns).where(tuple_(model.machine_id, model.shift_id).in_(chunk))
            existing.update(tuple(row) for row in session.execute(stmt))

    new_rows = [r for r, k in zip(rows, keys, strict=True) if k not in existing]
    old_rows = [r for r, k in zip(rows, keys, strict=True) if k in existing]
    if new_rows:
        session.execute(insert(model), new_rows)
    if old_rows:
        session.execute(update(model), old_rows)  # ORM bulk UPDATE по первичному ключу
    return TableStats(rows=len(rows), inserted=len(new_rows), updated=len(old_rows))


def _ensure_machines(session: Session, machine_ids: set[str]) -> None:
    if not machine_ids:
        return
    known = set(session.scalars(select(models.Machine.machine_id).where(models.Machine.machine_id.in_(machine_ids))))
    missing = sorted(machine_ids - known)
    if missing:
        session.execute(insert(models.Machine), [{"machine_id": m} for m in missing])


def _check_shift_refs(session: Session, parsed: dict[str, list[dict[str, Any]]]) -> list[ImportIssue]:
    """Каждая строка фактов должна ссылаться на смену, которая есть в БД (или пришла в этой загрузке)."""
    refs: dict[tuple[str, str, str], int] = defaultdict(int)
    for kind, rows in parsed.items():
        if kind == "shifts":
            continue
        for r in rows:
            refs[(FILE_SPECS[kind].filename, r["machine_id"], r["shift_id"])] += 1
    pairs = sorted({(m, s) for _, m, s in refs})
    known: set[tuple[str, str]] = set()
    for chunk in _chunks(pairs, 200):
        stmt = select(models.Shift.machine_id, models.Shift.shift_id).where(
            tuple_(models.Shift.machine_id, models.Shift.shift_id).in_(chunk)
        )
        known.update(tuple(row) for row in session.execute(stmt))
    return [
        ImportIssue(
            "shift_not_found",
            f"Смена {shift_id} станка {machine_id} не найдена: строк — {count}. "
            f"Загрузите shifts.csv вместе с этим файлом или раньше",
            file=filename,
            machine_id=machine_id,
            shift_id=shift_id,
        )
        for (filename, machine_id, shift_id), count in sorted(refs.items())
        if (machine_id, shift_id) not in known
    ]


def _shift_filter(model: type[models.Base], machine_id: str, shift_id: str) -> Any:
    return (model.machine_id == machine_id) & (model.shift_id == shift_id)


def check_shift_consistency(
    session: Session,
    machine_id: str,
    shift_id: str,
) -> tuple[list[ImportIssue], list[ImportIssue]]:
    """Проверка итогового состояния смены в БД. Возвращает (ошибки, предупреждения)."""
    errors: list[ImportIssue] = []
    warnings: list[ImportIssue] = []
    loc = {"machine_id": machine_id, "shift_id": shift_id}

    shift = session.get(models.Shift, (machine_id, shift_id))
    if shift is None:
        return errors, warnings

    states = session.scalars(
        select(models.StateInterval)
        .where(_shift_filter(models.StateInterval, machine_id, shift_id))
        .order_by(models.StateInterval.start)
    ).all()
    breaks = session.scalars(
        select(models.PlannedBreak).where(_shift_filter(models.PlannedBreak, machine_id, shift_id))
    ).all()

    # Пересечения интервалов состояний — ошибка: одна и та же минута не может быть и работой, и остановкой
    for prev, cur in itertools.pairwise(states):
        if prev.end is None or prev.end > cur.start:
            errors.append(
                ImportIssue(
                    "states_overlap",
                    f"Интервалы {prev.record_id} и {cur.record_id} пересекаются "
                    f"({fmt_hm(cur.start)} < конец {prev.record_id})",
                    file="states.csv",
                    **loc,
                )
            )

    for s in states:
        if s.start < shift.start or (s.end is not None and s.end > shift.end):
            warnings.append(
                ImportIssue(
                    "state_outside_shift",
                    f"Интервал {s.record_id} выходит за границы смены {fmt_hm(shift.start)}–{fmt_hm(shift.end)}",
                    file="states.csv",
                    **loc,
                )
            )

    if states:
        cursor = shift.start
        for s in states:
            if s.start > cursor:
                warnings.append(
                    ImportIssue(
                        "states_gap",
                        f"Нет данных о состоянии {fmt_hm(cursor)}–{fmt_hm(s.start)}",
                        file="states.csv",
                        **loc,
                    )
                )
            if s.end is not None:
                cursor = max(cursor, s.end)
        if cursor < shift.end:
            warnings.append(
                ImportIssue(
                    "states_gap",
                    f"Нет данных о состоянии {fmt_hm(cursor)}–{fmt_hm(shift.end)}",
                    file="states.csv",
                    **loc,
                )
            )

    # planned_seconds должен быть «смена минус перерывы»
    duration_s = (shift.end - shift.start).total_seconds()
    break_s = sum((b.end - b.start).total_seconds() for b in breaks)
    if abs(duration_s - break_s - shift.planned_seconds) > _TOLERANCE_S:
        warnings.append(
            ImportIssue(
                "planned_seconds_mismatch",
                f"planned_seconds = {shift.planned_seconds} с, а длительность смены минус перерывы = "
                f"{duration_s - break_s:.0f} с. В расчёте используется planned_seconds",
                file="shifts.csv",
                **loc,
            )
        )

    break_state_s = sum((s.end - s.start).total_seconds() for s in states if s.state == "BREAK" and s.end)
    if states and abs(break_state_s - break_s) > _TOLERANCE_S:
        warnings.append(
            ImportIssue(
                "breaks_mismatch",
                f"BREAK в журнале состояний — {break_state_s / 60:.0f} мин, "
                f"по расписанию перерывов — {break_s / 60:.0f} мин",
                file="states.csv",
                **loc,
            )
        )

    no_signal_s = sum((s.end - s.start).total_seconds() for s in states if s.state == "NO_SIGNAL" and s.end)
    if no_signal_s > 0:
        coverage = 100 * (1 - no_signal_s / shift.planned_seconds)
        warnings.append(
            ImportIssue(
                "incomplete_shift",
                f"Неполная смена: нет связи {no_signal_s / 60:.0f} мин, покрытие данными {coverage:.2f} %",
                file="states.csv",
                **loc,
            )
        )

    # Сверка выпуска: сумма по циклам дублирует сводку качества
    quality = session.get(models.QualityReport, (machine_id, shift_id))
    cycles_sum, cycles_count = session.execute(
        select(func.coalesce(func.sum(models.Cycle.produced), 0), func.count()).where(
            _shift_filter(models.Cycle, machine_id, shift_id)
        )
    ).one()
    if quality is None:
        if states:
            warnings.append(
                ImportIssue(
                    "quality_missing", "Нет сводки качества — качество и OEE не рассчитать", file="quality.csv", **loc
                )
            )
    elif cycles_count and cycles_sum != quality.produced:
        warnings.append(
            ImportIssue(
                "cycles_mismatch",
                f"Сумма produced по циклам ({cycles_sum}) не совпадает со сводкой качества ({quality.produced})",
                file="cycles.csv",
                **loc,
            )
        )

    # Сообщения и заметки, которые не удалось привязать ни к одной остановке
    stops = [s for s in states if s.state == "STOP"]
    messages = session.scalars(
        select(models.MachineMessage).where(_shift_filter(models.MachineMessage, machine_id, shift_id))
    ).all()
    notes = session.scalars(
        select(models.MasterNote).where(_shift_filter(models.MasterNote, machine_id, shift_id))
    ).all()
    for m in unmatched_messages(stops, messages):
        warnings.append(
            ImportIssue(
                "message_outside_stop",
                f"Сообщение {m.record_id} ({fmt_hm(m.time)}) не попадает ни в одну остановку",
                file="messages.csv",
                **loc,
            )
        )
    for n in unmatched_notes(stops, notes):
        warnings.append(
            ImportIssue(
                "note_outside_stop",
                f"Заметка {n.record_id} ({fmt_hm(n.start)}–{fmt_hm(n.end)}) не пересекается ни с одной остановкой",
                file="notes.csv",
                **loc,
            )
        )

    return errors, warnings


def import_files(session: Session, files: Mapping[str, bytes], source: str) -> ImportResult:
    """Импорт набора CSV: имя файла → содержимое. Атомарно: либо всё, либо ничего."""
    errors: list[ImportIssue] = []
    warnings: list[ImportIssue] = []
    contents: dict[str, bytes] = {}

    for name, content in files.items():
        filename = Path(name).name.lower()
        spec = _SPEC_BY_FILENAME.get(filename)
        if spec is None:
            warnings.append(
                ImportIssue(
                    "unknown_file", f"Файл пропущен: ожидаются {', '.join(_SPEC_BY_FILENAME)}", file=Path(name).name
                )
            )
            continue
        if spec.kind in contents:
            errors.append(ImportIssue("duplicate_file", "Файл передан дважды", file=spec.filename))
            continue
        contents[spec.kind] = content

    if not contents and not errors:
        raise ImportSourceError(f"Нет ни одного файла данных. Ожидаются: {', '.join(_SPEC_BY_FILENAME)}")

    parsed: dict[str, list[dict[str, Any]]] = {}
    for kind, spec in FILE_SPECS.items():  # фиксированный порядок
        if kind in contents:
            parsed[kind] = _parse_file(spec, contents[kind], errors)
    if errors:
        raise ImportValidationError(errors)

    stats: dict[str, TableStats] = {}
    affected: set[tuple[str, str]] = {(r["machine_id"], r["shift_id"]) for rows in parsed.values() for r in rows}
    try:
        if "shifts" in parsed:
            _ensure_machines(session, {r["machine_id"] for r in parsed["shifts"]})
            stats["shifts"] = _upsert(session, FILE_SPECS["shifts"], parsed["shifts"])

        errors.extend(_check_shift_refs(session, parsed))
        if errors:
            raise ImportValidationError(errors)

        for kind, rows in parsed.items():
            if kind != "shifts":
                stats[kind] = _upsert(session, FILE_SPECS[kind], rows)
        session.flush()

        for machine_id, shift_id in sorted(affected):
            shift_errors, shift_warnings = check_shift_consistency(session, machine_id, shift_id)
            errors.extend(shift_errors)
            warnings.extend(shift_warnings)
        if errors:
            raise ImportValidationError(errors)

        run = models.ImportRun(
            source=source,
            stats={k: asdict(v) for k, v in stats.items()},
            warnings=[asdict(w) for w in warnings],
        )
        session.add(run)
        session.commit()
    except Exception:
        session.rollback()
        raise

    return ImportResult(
        source=source,
        shifts=sorted({shift_id for _, shift_id in affected}),
        files=stats,
        warnings=warnings,
        run_id=run.id,
        shift_keys=affected,
    )


def read_source(path: Path) -> dict[str, bytes]:
    """Каталог → все известные CSV в нём; файл → только он."""
    if path.is_file():
        return {path.name: path.read_bytes()}
    if path.is_dir():
        files = {p.name: p.read_bytes() for p in sorted(path.iterdir()) if p.name.lower() in _SPEC_BY_FILENAME}
        if not files:
            raise ImportSourceError(f"В каталоге {path} нет файлов данных ({', '.join(_SPEC_BY_FILENAME)})")
        return files
    raise ImportSourceError(f"Путь не найден: {path}", status_code=404)


def import_path(session: Session, raw_path: str, restrict_to_data_dir: bool = True) -> ImportResult:
    """Импорт из каталога на сервере. Через API разрешены только пути внутри DATA_DIR."""
    path = resolve_project_path(raw_path)
    if restrict_to_data_dir:
        data_dir = get_settings().resolved_data_dir
        if not path.is_relative_to(data_dir):
            # Абсолютный путь сервера наружу не показываем
            shown = data_dir.relative_to(PROJECT_ROOT) if data_dir.is_relative_to(PROJECT_ROOT) else data_dir.name
            raise ImportSourceError(f"Путь должен быть внутри каталога данных {shown}/")
    try:
        source = str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        source = str(path)
    return import_files(session, read_source(path), source=source)


@dataclass(frozen=True)
class ImportSource:
    """Каталог с данными, который можно загрузить: экран показывает его вместо жёстких путей."""

    path: str  # относительно корня проекта
    shift_ids: list[str]
    machine_ids: list[str]
    has_cycles: bool


def discover_sources(depth: int = 3) -> list[ImportSource]:
    """Каталоги внутри DATA_DIR с shifts.csv — источник для выбора на экране импорта."""
    root = get_settings().resolved_data_dir
    if not root.is_dir():
        return []
    found: list[ImportSource] = []
    for shifts_csv in sorted(root.rglob("shifts.csv")):
        directory = shifts_csv.parent
        try:
            rel = directory.relative_to(PROJECT_ROOT)
        except ValueError:
            continue
        if len(rel.parts) - 1 > depth:  # глубже — скорее всего бэкап, а не набор смены
            continue
        try:
            rows = list(csv.DictReader(io.StringIO(shifts_csv.read_text(encoding="utf-8-sig"))))
        except (OSError, UnicodeDecodeError, csv.Error):
            continue
        found.append(
            ImportSource(
                path=str(rel),
                shift_ids=[r.get("shift_id", "") for r in rows if r.get("shift_id")],
                machine_ids=sorted({r.get("machine_id", "") for r in rows if r.get("machine_id")}),
                has_cycles=(directory / "cycles.csv").exists(),
            )
        )

    # Эталонный набор — первым, затем по пути; одинаковые наборы смен показываем один раз
    found.sort(key=lambda s: (0 if "seed" in Path(s.path).parts else 1, s.path))
    unique: list[ImportSource] = []
    seen: set[tuple[tuple[str, ...], tuple[str, ...]]] = set()
    for source in found:
        key = (tuple(source.shift_ids), tuple(source.machine_ids))
        if key in seen:
            continue
        seen.add(key)
        unique.append(source)
    return unique


# --- CLI ----------------------------------------------------------------------------------------


def _resolve_cli_path(raw: str) -> str:
    """В CLI относительный путь ищем сначала от текущего каталога, затем от корня проекта."""
    cwd_path = Path(raw).resolve()
    return str(cwd_path) if cwd_path.exists() else raw


def _print_result(result: ImportResult) -> None:
    print(f"Источник: {result.source}")
    print(f"Смены: {', '.join(result.shifts) or '—'}")
    print(f"{'файл':<16}{'строк':>8}{'новых':>8}{'обновлено':>11}")
    for kind, s in result.files.items():
        print(f"{kind:<16}{s.rows:>8}{s.inserted:>8}{s.updated:>11}")
    if result.warnings:
        print(f"Предупреждения ({len(result.warnings)}):")
        for w in result.warnings:
            where = " ".join(x for x in (w.shift_id, w.file) if x)
            print(f"  [{w.code}] {where}: {w.message}")
    else:
        print("Предупреждений нет")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.importer", description="Импорт CSV в OEE-систему")
    parser.add_argument("paths", nargs="+", help="каталог с CSV (например data/basic/S01) или отдельный файл")
    parser.add_argument("--no-classify", action="store_true", help="не классифицировать остановки после загрузки")
    args = parser.parse_args(argv)

    from app.db import SessionLocal, init_db
    from app.stop_service import classify_shift_keys

    init_db()
    exit_code = 0
    for raw in args.paths:
        with SessionLocal() as session:
            try:
                result = import_path(session, _resolve_cli_path(raw), restrict_to_data_dir=False)
                _print_result(result)
                if not args.no_classify:
                    stats = classify_shift_keys(session, result.shift_keys)
                    print(
                        f"Классификация остановок: всего {stats.stops_total}, новых {stats.classified} "
                        f"(llm {stats.by_source['llm']}, правила {stats.by_source['rules']}), из кеша {stats.cached}"
                    )
            except ImportValidationError as exc:
                exit_code = 1
                print(f"{raw}: {exc}", file=sys.stderr)
                for e in exc.errors:
                    where = ":".join(str(x) for x in (e.file, e.row) if x is not None)
                    print(f"  [{e.code}] {where} {e.message}", file=sys.stderr)
            except ImportSourceError as exc:
                exit_code = 1
                print(f"{raw}: {exc}", file=sys.stderr)
        print()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
