"""Итоги импорта: счётчики по таблицам и результат для API и CLI."""

from dataclasses import dataclass, field

from app.importer.errors import ImportIssue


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
