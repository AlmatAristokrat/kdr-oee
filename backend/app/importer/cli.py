"""CLI импорта: `python -m app.importer <путь> ...`."""

import argparse
import sys
from pathlib import Path

from app.importer.discovery import import_path
from app.importer.errors import ImportSourceError, ImportValidationError
from app.importer.results import ImportResult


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

    from app.db import SessionLocal
    from app.stop_service import classify_shift_keys

    # Схему готовит Alembic (`task migrate` / `task seed`): create_all в рабочей базе запрещён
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
