"""Поиск наборов CSV на диске и импорт по пути."""

import csv
import io
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import PROJECT_ROOT, get_settings, resolve_project_path
from app.importer.errors import ImportSourceError
from app.importer.parsing import _SPEC_BY_FILENAME
from app.importer.results import ImportResult
from app.importer.store import import_files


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
