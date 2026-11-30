"""Выгрузка OpenAPI-схемы для генерации клиента: python -m app.cli.openapi.

Схема — контракт между бэкендом и фронтендом. `npm run gen` в frontend/ читает этот файл
и генерирует типы и SDK; `npm run gen:check` падает, если схема или клиент устарели.
"""

import json
from pathlib import Path

from app.main import app

# backend/app/cli/openapi.py -> корень репозитория
OUTPUT = Path(__file__).resolve().parents[3] / "openapi.json"

def main() -> int:
    schema = app.openapi()
    OUTPUT.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"{OUTPUT}: {len(schema['paths'])} путей, {len(schema['components']['schemas'])} схем")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
