"""Запись в БД: идемпотентный upsert по естественным ключам в одной транзакции."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from sqlalchemy import insert, select, tuple_, update
from sqlalchemy.orm import Session

from app import models
from app.importer.consistency import check_shift_consistency
from app.importer.errors import ImportIssue, ImportSourceError, ImportValidationError
from app.importer.parsing import _SPEC_BY_FILENAME, FILE_SPECS, FileSpec, _parse_file
from app.importer.results import ImportResult, TableStats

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


def _screen_note_ids(session: Session, rows: Sequence[dict[str, Any]]) -> set[str]:
    """Заметки с экрана среди тех, что пришли повторно: импорт не должен сделать их импортированными."""
    if not rows:
        return set()
    ids = [r["record_id"] for r in rows]
    return set(
        session.scalars(
            select(models.MasterNote.record_id).where(
                models.MasterNote.record_id.in_(ids), models.MasterNote.source == "screen"
            )
        )
    )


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
    # Заметку, написанную мастером на экране, повторный импорт не переписывает: human input главнее
    screen_notes = _screen_note_ids(session, parsed.get("notes", []))
    if screen_notes:
        parsed["notes"] = [r for r in parsed["notes"] if r["record_id"] not in screen_notes]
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
