# AGENTS.md — KDR OEE

Прототип OEE-системы для термопластавтоматов (кейс KDR&Arida). Прочитай этот файл до правок:
это контракт между сессиями. Структура — `docs/ARCHITECTURE.md`,
контракт API — `API.md`, интеграция — `docs/INTEGRATION.md`, пилот — `docs/PILOT.md`,
принятые решения — `docs/adr/`.

## Что это

FastAPI + SQLAlchemy 2.0 + Pydantic v2 считают OEE смены и причины остановок; React + Vite показывает
экран смены. Данные — синтетические CSV из кейса (`data/seed/S01` трекнут, остальное кладётся в `data/`).

## Железные правила

1. **Цифры не трогать произвольно.** `450 мин / 50 мин / 400 мин / 88,89 % / 90 % / 95 % / 76 % / 132 шт / 1800 шт`
   — эталон из кейса. Любая правка `oee.py` проверяется `task selfcheck`.
2. **Чистая логика без ввода-вывода.** `oee.py`, `matching.py`, `ai/fallback_rules.py`, `ai/types.py`
   не импортируют `fastapi`/`sqlalchemy`/`httpx`/`pydantic`. Проверяется `backend/tests/test_layering.py`.
3. **Схема — только Alembic.** `create_all` — только в тестах (`AUTO_MIGRATE=false`).
4. **Зависимости — в одну сторону:** `main → api → (stop_service | importer | events) → queries → models`;
   `config`/`db` — фундамент, они не импортируют ничего из `app`.
5. **Модуль пишет только свои таблицы.** Читать чужие — можно.
6. **ИИ за поверхностью пакета:** снаружи только `from app.ai import classify_stop, ...`;
   внутренние модули (`app.ai.classifier`) другим пакетам импортировать нельзя — есть в тесте слоёв.
7. **Данные жюри не коммитить.** `.jury_tmp/` в `.gitignore`.
8. **`main` всегда разворачивается.** Тег `demo-N` на каждый зелёный `task check`.

## Команды (все — через Taskfile)

```
task setup          # .env из примера + зависимости (uv, npm ×2)
task dev            # API :8000 + экран :5173
task demo           # то же, но сразу к защите

task test           # pytest (отдельная тестовая БД)   task test-llm   # с живым вызовом модели
task test-web       # тесты фронтенда (vitest)          task db-up      # PostgreSQL из compose
task typecheck      # mypy по ядру и контрактам         task lint       # ruff + oxlint + tsc
task selfcheck      # сверка с числами кейса           task fmt        # ruff format

task gen            # openapi.json + клиент фронтенда
task gen-check      # падает, если клиент устарел
task migrate        # alembic upgrade head             task schema-check # миграции не разошлись

task check          # lint + typecheck + test + test-web + selfcheck + gen-check + schema-check + build
task seed           # загрузить data/seed/S01

task docker-up / docker-down / docker-reset / docker-logs   # docker compose или podman compose
```

## Стиль

- Python 3.11+, типы везде, `from __future__ import annotations` не нужен (3.11+ ок).
- Комментарии и тексты интерфейса — по-русски, идентификаторы — по-английски.
- Ответы API: числа без округления + `*_pct` с 4 знаками; округление — только в UI.
- Ошибки: единый конверт `{"detail": "...", "errors": [...]}` на русском.
