# План разработки: 100/100 и архитектура уровня пилота

Документ — рабочий контракт между сессиями. Меняется только вместе с кодом.
Структура и правила взяты из проверенного шаблона `classgrid` (модульный монолит,
`cmd/*` на каждый бинарь, вертикальные срезы `modules/<домен>`, Taskfile как единственный вход).
Go-специфичные части заменены на конвенции FastAPI — см. `docs/ARCHITECTURE.md`, раздел 2а.

## 0. Что оптимизируем

Две разные таблицы критериев, обе нужно закрыть. Баллы — из PDF жюри, требования — из PDF участника.

| Баллы | Критерий | Чем закрывается (артефакт) |
|---|---|---|
| 10 | Загрузка смены S01 | `task demo` + кнопка «Импорт» + трекнутый `data/seed/S01` |
| 10 | План / факт / брак / недовыпуск | `KpiStrip` + `ShiftSummary` |
| 15 | A, P, Q по 5 | `oee.py` (чистые функции) + `calculation`/`inputs` в API |
| 10 | Итоговый OEE | гейдж + `oee_pct` |
| 5 | Исходные величины с единицами | модалка «Расчёт», все поля с `unit` |
| 10 | Модель вживую | `POST /stops/{id}/classify?force=true` + кнопка «Пересчитать» |
| 10 | Обоснованная категория | порт `Classifier` + 3 адаптера + калибровка уверенности |
| 10 | Объяснение ссылается на обе записи | валидация ответа модели + пилюли `evidence_ids` |
| 10 | Выбор мастера сохранён | `master_decisions` (append-only, история) |
| 10 | Пересчёт при неизменных 50 мин и 76 % | блок «OEE не изменился» в карточке решения |
| 25 | Техническое качество | `docs/ARCHITECTURE.md`, ADR, порты/адаптеры, тесты, Taskfile, CI из чистого клона |
| 20 | Готовность к пилоту | Alembic, seed, `/ready`, RabbitMQ, API-key, docker-compose, backup |
| 10 | Удобство | типографика ≥12 px, легенда таймлайна, однозначные подписи |
| бонус | Эмулятор | RabbitMQ-продюсер + `POST /api/simulate` + живой WebSocket |

## 1. Правила потока

- `main` всегда разворачивается: тег `demo-<N>` ставится на каждый зелёный прогон.
- Один поток — свой набор файлов (матрица владения ниже). Общие файлы (`main.py`, `db.py`, `schemas.py`,
  `styles.css`, `api.ts`) правит только координатор, остальные присылают патч.
- Приёмка волны: `task check` (тесты + lint + tsc + сборка фронта) из **чистого клона**.
- Рефакторинг не ломает поведение: после каждого шага `task test` зелёный, иначе откат.
- Данные жюри в репозиторий не попадают (`.jury_tmp/` в `.gitignore`).

## 2. Волны

### Волна 0. Паритет и страховка (последовательно, ~1 ч) — блокирует всё

> **Сделано, тег `demo-1`.** С чистого клона: `uv sync --frozen` → `npm ci` (фронт + кодогенератор)
> → `task check` зелёный → автоимпорт показывает S01 с OEE 76,00 %, 50 мин, 132 шт.

Сейчас `HEAD` ≠ работающее приложение: 30 изменённых и 6 неотслеживаемых файлов
(`ImportDialog.tsx`, `ai/embeddings.py`, `frontend/Dockerfile`, `nginx.conf`, `.dockerignore`, `ci.yml`).
Чистый клон — другое, более старое приложение.

1. Закоммитить всё; прогнать демо из свежего `git clone`; поставить тег `demo-1`.
2. `data/seed/S01/` — трекнутый набор (синтетические данные уже лежат в `backend/tests/fixtures/S01`).
   `AUTO_IMPORT_ON_START=true`, `AUTO_IMPORT_PATH=data/seed/S01` по умолчанию → `up` сразу на 76 %.
3. `pyproject.toml` + `uv.lock` (uv 0.13 стоит в системе), `requirements` оставить как обёртку;
   туда же конфиг `ruff`, `mypy`, `pytest`; `[project.scripts]` для `oee-api/worker/seed/migrate`.
4. `Taskfile.yml`: `setup dev api web worker seed demo test lint fmt check docker-up docker-down`.
5. `.github/workflows/ci.yml` в git; CI гоняет `task check` на чистом клоне.

**Готово, когда:** `git clone && task setup && task test && task demo` даёт OEE 76,00 %, 50 мин, 132 шт, 64+ теста зелёные.

### Волна 1. Корректность (3 потока, разные файлы, ~4 ч)

| Поток | Файлы | Работа | Критерий приёмки |
|---|---|---|---|
| A. Числа | `app/modules/shifts/{schemas,domain}.py`, `app/api/shifts.py` | `pct()` → 4 знака (формат ответов); отдельные поля `*_raw` не округляются | A/P/Q/OEE совпадают с эталоном до 4 знаков |
| B. ИИ | `app/ai/*`, `app/stop_service.py`, `app/queries.py` | кеш классификаций по `input_hash` (не «последняя строка»); лексикон правил (`оснастк`, `биг-бэг`, `привез`, `пробн\w* детал`); «нет ключевого слова» ≠ «нет информации»; калибровка уверенности | 24/24 остановки без LLM; после прогона эмулятора `S01-D0` не просит уточнения |
| C. Приём | `app/events.py`, `app/api/events.py`, `app/db.py`, `app/main.py` | идемпотентный повтор `state` (сейчас 422); `WAL`+`busy_timeout`+`pool_pre_ping`; `IntegrityError→409`, `OperationalError→503` | повтор события → 200; параллельный импорт+поток не даёт 500 |

Тесты: корпус парафразов (S11/S12-подобные формулировки) в `tests/test_ai_paraphrase.py`.

### Волна 2. Архитектура: ядро и модули (последовательно, ~6 ч)

Структура — в `docs/ARCHITECTURE.md`. Порядок строго такой, после каждого шага `task test`:

1. `app/core/` — `config, db, logging, errors, security, bus, clock, ids`. Без бизнес-знаний.
2. `app/dependencies.py` — `Annotated`-алиасы (`SessionDep`, `ClassifierDep`, `ApiKeyDep`), вместо самописного контейнера;
   все эндпоинты переводятся со старого `= Depends(get_session)` на алиасы.
3. `app/modules/shifts|stops|imports|analytics|ingest|ai` — срез `router.py → service.py → queries.py`,
   `schemas.py` локально; классы-репозитории не вводим (единица работы — `Session`).
   `oee.py`/`matching.py` остаются чистыми и переезжают в `modules/shifts/domain.py`
   и `modules/ingest/matching.py` **без изменения логики**.
4. Порты и адаптеры ИИ: `modules/ai/ports.py` (`Classifier`, `EvidenceAssessor`), адаптеры
   `rules.py`, `embeddings.py`, `llm.py`, `chain.py` (порядок + фолбэк + метрики).
5. `app/routers.py` собирает `include_router`; `main.py` остаётся фабрикой приложения.
6. ADR в `docs/adr/`: 0001 SQLite→Postgres, 0002 NO_SIGNAL, 0003 кеш по хешу, 0004 шина событий,
   0005 порты ИИ, 0006 идемпотентность приёма.

**Готово, когда:** ни один срез не импортирует `queries.py` другого среза; `app/core` не импортирует `modules`;
`task test` зелёный; поведение демо идентично (диффом ответов API до/после).

### Волна 3. Инфраструктура: PostgreSQL и RabbitMQ (~7 ч, новые файлы и compose)

Две вещи меняют compose один раз, поэтому делаются вместе.

**PostgreSQL.** SQLite остаётся для `task dev`, тестов и ноутбука жюри (нулевые зависимости),
но `docker compose up` — это уже PostgreSQL: `postgres:17-alpine` + `pg_isready` healthcheck +
`depends_on: service_healthy` + том `oee-pg`. Миграции — Alembic baseline
(`backend/migrations/`, `python -m app.cli.migrate`); `create_all` остаётся только в тестах.
В CI — матрица: прогон тестов на SQLite и на PostgreSQL (`services: postgres`).
Драйвер: `psycopg[binary]` в зависимостях. ADR 0001 дополняется цифрами: ~720 циклов на смену
на станок, 10 станков × 3 смены ≈ 21 тыс. строк в сутки, один писатель SQLite — потолок.

**RabbitMQ.**

```
эмулятор/шлюз → exchange oee.events (topic, durable)
                 ├─ очередь oee.ingest → worker: apply_event + дедуп по event_id → БД
                 └─ DLQ oee.ingest.dlq
        worker → exchange oee.stream (fanout) → очередь на процесс → WebSocket
```

1. `app/core/bus.py`: `Publisher`/`Consumer` протоколы, `NullBus` (in-process), `RabbitBus` (aio-pika).
2. `app/worker.py` — консьюмер с дедупликацией и DLQ; `app/api` — только публикует.
3. `POST /api/simulate` — запуск эмулятора из UI (кнопка «Play»), без терминала на защите.
4. `docker-compose.yml`: `rabbitmq:3-management` + healthcheck; `EVENT_BUS=none|rabbitmq`.
5. Метрика «событий в секунду» в `/ready` для наглядности на демо.

**Готово, когда:** `docker compose up` поднимает PG + RabbitMQ, миграции применяются на старте,
тесты зелёные в обоих режимах БД, эмулятор наполняет БД через брокер, два воркера uvicorn
получают события (WS-fanout), брокер падает → `NullBus` держит демо.

### Волна 4. Готовность к пилоту (~5 ч)

1. `/live` (всегда 200) и `/ready` (503 при недоступной БД) — сейчас health отдаёт 200 со сломанной БД.
2. JSON-логи + `request-id` + счётчики падений ИИ; `LOG_LEVEL` из env.
3. `X-API-Key` на write-эндпоинты, `author` из ключа, лимиты размера загрузки и числа строк.
4. Docker: non-root, `HEALTHCHECK`, `.dockerignore`, пиннинг версий; `deploy/docker-compose.prod.yml`.
5. README-раздел «перенос журналов заказчика»: таблица соответствия колонок, `dry-run` импорта,
   backup/restore PostgreSQL (`pg_dump`), кто и как вносит новые данные.
6. `import-linter`: публичная поверхность `modules/<домен>/__init__.py` (`__all__`) + контракты
   `independence` и `layers` в CI — границы модулей проверяются, а не только описаны.

### Волна 5. Фронтенд (~6 ч, 2 потока)

**Структура** (зеркалит вертикальные срезы бэкенда — один способ думать в обеих половинах):

```
frontend/src/
  app/            App.tsx, main.tsx, ErrorBoundary
  features/shift/   ShiftScreen, components/{KpiStrip,OeePanel,StopsPanel,Timeline,StopDrawer},
                    hooks/useShiftFeed.ts, api.ts (обёртки над сгенерированным SDK)
  features/import/  ImportDialog.tsx
  components/ui/    icons, кнопки, бейджи — только бездоменные примитивы
  lib/              format.ts, categories.ts (чистые функции)
  api/gen/          сгенерировано hey-api — руками не правится
  styles/           styles.css → tokens.css + компонентные файлы
```

Внедряем из boilerplate-практик: co-location по фиче, алиас `@/` (в `tsconfig` + `vite`),
`lib/` для чистых функций, `ErrorBoundary` (сейчас при дрейфе контракта — белый экран),
Vitest + Testing Library на два smoke-теста (экран смены и карточка решения).

Осознанно **не берём**: TanStack Router (один экран), Zustand и TanStack Query (состояние живёт
в `useShiftFeed`, поток идёт по WebSocket — кеш Query будет с ним спорить), ky (HTTP-слой —
сгенерированный клиент), Shadcn/Tailwind (переписывать 3 тыс. строк HUD-CSS перед защитой —
риск, не рефакторинг), Storybook/MSW/i18n (нет второй локали, мок-бэкенда не нужно).

**Поток A** (`StopDrawer.tsx`, `useShiftFeed.ts`): блок «OEE не изменился: 76,00 % · простой 50 мин»
в карточке решения.
**Поток B** (`styles.css`, `Timeline.tsx`, `TopBar.tsx`): легенда таймлайна, тип ≥12 px, контраст
`--muted-2`, `:focus-visible` у `select`, подпись «Крупнейшая остановка», маркер неполной смены.

Опционально: PWA + offline-очередь решений мастера (`IndexedDB` → повтор при реконнекте).

### Волна 6. Сдача (~3 ч)

1. `python -m app.selfcheck` — сверка с **опубликованными в кейсе** числами
   (450 / 50 / 400 / 88,89 / 90 / 95 / 76 / 132 / 1800). Данные жюри не используем.
2. `docs/DEMO.md` — раскадровка 5 минут с точными кликами и ожидаемыми числами.
3. Финальный проход README/API.md, скриншоты, тег `demo-final`.

## 3. Матрица владения файлами (для параллельных агентов)

| Поток | Владеет | Не трогает |
|---|---|---|
| A. Числа | `schemas.py`, `oee.py`, `api/shifts.py`, `api/analytics.py` | `app/ai/*`, `events.py`, фронт |
| B. ИИ | `app/ai/*`, `stop_service.py`, `queries.py` | `oee.py`, `events.py` |
| C. Приём | `events.py`, `api/events.py`, `db.py`, `main.py` | `schemas.py` (только через координатора) |
| D. Шина | `app/core/bus.py`, `app/worker.py`, `app/modules/ingest/*`, compose | `app/modules/shifts/domain.py`, `app/modules/ai/*` |
| E. Фронт-карточка | `StopDrawer.tsx`, `useShiftFeed.ts`, `ImportDialog.tsx` | `styles.css` |
| F. Фронт-стиль | `styles.css`, `Timeline.tsx`, `TopBar.tsx` | `StopDrawer.tsx` |
| G. Документы | `docs/*`, `README.md`, `Taskfile.yml`, `deploy/*` | `app/*` |

Одновременно — не больше 3 потоков. Волна 2 (рефакторинг ядра) всегда одна сессия.

## 4. Риски

| Риск | Митигация |
|---|---|
| Рефакторинг ломает демо | тег `demo-N` на каждый зелёный прогон; откат на тег |
| Нет сети/ключа на защите | правила + эмбеддинги дают 24/24 без LLM (волна 1, поток B) |
| Нет docker на машине жюри | основной путь — `task setup && task dev`; compose — альтернатива |
| Пустая БД на чистом клоне | трекнутый `data/seed/S01` + автоимпорт |
| Брокер падает на сцене | `NullBus` по умолчанию, RabbitMQ включается флагом |
| Утечка данных жюри в репозиторий | `.jury_tmp/` в `.gitignore`, `selfcheck` только по числам из кейса |
