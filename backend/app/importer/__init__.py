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

Пакет вместо одного файла на 823 строки: `errors` → `parsing` → `results`/`store` (через `consistency`)
→ `discovery` → `cli`. Реэкспорт ниже сохраняет привычный импорт `from app.importer import import_path`
— менять вызовы не нужно.
"""

from app.importer.consistency import check_shift_consistency
from app.importer.discovery import ImportSource, discover_sources, import_path, read_source
from app.importer.errors import ImportIssue, ImportSourceError, ImportValidationError
from app.importer.parsing import FILE_SPECS, QUALITY_SCOPES, STATES, FileSpec
from app.importer.results import ImportResult, TableStats
from app.importer.store import import_files

__all__ = [
    "FILE_SPECS",
    "QUALITY_SCOPES",
    "STATES",
    "FileSpec",
    "ImportIssue",
    "ImportResult",
    "ImportSource",
    "ImportSourceError",
    "ImportValidationError",
    "TableStats",
    "check_shift_consistency",
    "discover_sources",
    "import_files",
    "import_path",
    "read_source",
]
