# Архитектура: слои по ответственности, имена по домену

Правило размера: **19 HTTP-эндпоинтов (+ WebSocket), 11 таблиц, ~6,2 тыс. строк в `backend/app`, один экран.** Такую систему
читают за 10 минут. `modules/<домен>/{router,service,queries,schemas}` дал бы 24 файла по ~150 строк
и добавил навигацию, но не понимание: чтобы проследить одну остановку, пришлось бы открыть папку
домена вместо одного очевидного модуля. Поэтому архитектура — плоская, слои видны по именам файлов,
а не по вложенности.

## 1. Структура

```
backend/
  pyproject.toml            зависимости, ruff/mypy/pytest, [project.scripts]
  app/
    main.py                 фабрика приложения: middleware, обработчики ошибок, lifespan
    config.py               настройки из env/.env (pydantic-settings)
    db.py                   движок, сессия, PRAGMA (WAL/busy_timeout), pg-совместимость
    dependencies.py         Annotated-зависимости: SessionDep и параметры запросов
    models.py               11 таблиц, SQLAlchemy 2.0, UTCDateTime
    schemas/                Pydantic-контракты по домену:
      common.py               pct(), PlantDatetime, ErrorResponse, MessageOut/NoteOut
      shifts.py stops.py imports.py events.py analytics.py
      __init__.py             реэкспорт — `from app.schemas import ShiftSummary`
    oee.py                  ЧИСТАЯ логика OEE: формулы, объяснение расчёта
    matching.py             ЧИСТАЯ привязка сообщений и заметок к STOP
    queries.py              чтение БД → входы для чистых функций
    stop_service.py         оркестрация остановки: контекст → классификация → карточка → решение
    importer/               CSV → БД: валидация, идемпотентный upsert, сверки, поиск наборов
      __init__.py             публичная поверхность + __all__ (внешние импорты не менялись)
      errors results parsing consistency store discovery cli   — строго одна линия зависимостей
      __main__.py             python -m app.importer — CLI остался на месте
    events.py               живые события, показатели «на сейчас», WebSocket
    bus.py                  шина: обработка в процессе / RabbitMQ (обмены, очереди, DLQ, relay)
    worker.py               `python -m app.worker` — консьюмер — писать и классифицировать
    emulator.py             эмулятор ТПА (продюсер событий)
    ai/                     классификация: classifier, fallback_rules, embeddings, prompts, types
    api/                    роутеры по ресурсу: shifts, stops, imports, events, analytics, health
    cli/                    `python -m app.cli.{openapi,migrate,selfcheck,preflight}`
  migrations/               alembic — единственный способ менять схему (0001–0003)
  tests/                    плоско, по назначению в имени файла:
    test_oee_s01.py           числа кейса (76,00 %, 50 мин, 132 шт)
    test_classification_cache.py тесты приёмки: гонки, повтор событий, кеш
    test_worker.py            очереди, DLQ, повтор при недоступной БД
    test_screen_notes.py      заметка с экрана переживает прогон смены
    test_layering.py          границы слоёв (AST)
```

Почему так, а не иначе: имя файла говорит, что в нём лежит (`oee.py` — формулы, `queries.py` — SQL,
`importer/` — CSV), и это ровно та карта, которую ревьюер строит в голове за первые две минуты.

## 2. Правила — четыре, и они проверяемы

1. **Чистое ядро.** `oee.py`, `matching.py`, `ai/fallback_rules.py` не импортируют `fastapi`,
   `sqlalchemy`, `httpx`. Это гарантирует воспроизводимость цифр и позволяет тестировать формулы
   без БД. Проверяется одним AST-тестом `backend/tests/test_layering.py` — без внешних зависимостей.
2. **Одно направление зависимостей.**
   `api → (stop_service | importer | events) → queries → models`; `schemas` — листья;
   `config`/`db` — фундамент (их импортируют все, они не импортируют ничего из `app`).
   Обратный импорт — повод для ревью, а не для нового слоя.
3. **ИИ подключается аргументом, а не контейнером.** `classify_stop(ctx, settings, llm_call=None)`:
   тесты передают фейковый `llm_call`, прод — настройки провайдера. Это и есть порт; отдельный
   `ports.py` с `Protocol` ничего не добавит к функции из трёх аргументов.
4. **Формат не протекает в домен.** Доходчивое объяснение считает `oee.explain()`, JSON-поля —
   `schemas`. Домен не знает ни про HTTP, ни про проценты «с запятой».

## 2а. Соответствие конвенциям FastAPI

Официальная рекомендация для больших приложений: `app/main.py` + `app/dependencies.py` +
`app/routers/*` + `include_router`. Сверяемся так:

| Наше решение | Конвенция |
|---|---|
| `main.py` создаёт приложение и подключает роутеры | официально |
| `dependencies.py` с `SessionDep = Annotated[Session, Depends(get_session)]` | официально с 0.95 |
| `APIRouter(tags=..., responses=..., operation_id=...)` | официально |
| `pydantic-settings` в `config.py` | официально |
| `lifespan` вместо `@app.on_event` | официально |
| Alembic для схемы, `create_all` только в тестах | официально для прод-схемы |
| роутеры по ресурсу в `api/` (плоско, не по доменным пакетам) | официально для такого размера |
| `schemas/` — пакет по домену вместо одного файла на 337 строк | отступление по размеру, не по вкусу |
| `python -m app.worker` / `app.cli.*` | вместо Go-подобного `cmd/*.py`; `[project.scripts]` не нужен — модуль запуска достаточно |
| `import-linter` не нужен | границы проверяет `backend/tests/test_layering.py`: чистое ядро, поверхность `app.ai`, направление зависимостей внутри `importer/` |

## 3. Ключевые решения (ADR)

| # | Решение | Почему |
|---|---|---|
| 0001 | SQLite локально, PostgreSQL в compose — сменой `DATABASE_URL` | демо без зависимостей, пилот без правки кода |
| 0002 | `NO_SIGNAL` вычитается из планового времени, отдаём `coverage_pct` | иначе простой связи засчитывается как работа |
| 0003 | Кеш классификаций адресуется `input_hash`, а не «последней строкой» | устаревший вердикт не перетирает свежий |
| 0004 | Шина: обработка в процессе, RabbitMQ по флагу `EVENT_BUS` | демо не зависит от брокера, WS работает при нескольких воркерах |
| 0005 | Порты ИИ цепочкой llm → embeddings → rules | защита проходит без сети и ключа |
| 0006 | Приём идемпотентен по `(machine, shift, type, record_id, time)` | шлюзы доставляют at-least-once |
| 0007 | Синхронный SQLAlchemy + threadpool, без async-переписывания | см. ADR |
| 0008 | Запись и классификация — две очереди, порядок записи держит `x-single-active-consumer` | медленный ИИ не задерживает приём, события одной смены не переставляются |
| 0009 | Решения и заметки мастера — человеческий ввод, а не телеметрия: `reset` их не удаляет | прогон смены не должен стирать то, что мастер написал руками |
| 0010 | RabbitMQ: `ack`, DLQ, fanout `oee.stream`, две очереди | надёжность и развязка важнее простоты одной таблицы |
| 0011 | Экспорт в 1С — outbox и pull, без очереди | нужна сверка «отправлено/принято», а не пропускная способность |

## 4. Модель данных

11 таблиц, время в UTC (`UTCDateTime` скрывает разницу SQLite/PostgreSQL), интервалы полуоткрытые
`[start, end)`.

- Факты: `state_intervals`, `cycles`, `machine_messages`, `master_notes`, `quality_reports`, `planned_breaks`.
- План: `shifts` (PK `machine_id, shift_id`), `machines`.
- Разбор: `stop_classifications` (append-only + `input_hash`), `master_decisions` (append-only).
- Аудит: `import_runs`.

У `master_notes` есть `source` (`import` | `event` | `screen`) и `author` у заметки с экрана; `reset`
удаляет только не-`screen` заметки (ADR 0009). Индексы по `(machine_id, shift_id, время)` на всех
фактах. Смена считается целиком, импорт — пачками, LLM вызывается один раз на остановку.

## 5. Что это отвечает на «выдержит рост»

- приём событий отделён от расчёта шиной (ADR 0004) — воркеры масштабируются независимо от API;
- запись и классификация — две очереди: `oee.ingest` (prefetch 10) пишет и сразу подтверждает,
  `oee.classify` (prefetch 1) вызывает модель; медленный ИИ не держит приём (ADR 0008);
- порядок закрытия интервалов при нескольких воркерах держит `x-single-active-consumer` на
  `oee.ingest`, а не везение и не блокировки в коде;
- временная ошибка БД в режиме `rabbitmq` не отправляет сообщение в DLQ: воркер повторяет ту же
  доставку без `ack` с паузой 1…30 с, сохраняя порядок; постоянные ошибки уходят в DLQ, после
  `consumer_timeout` брокер возвращает неподтверждённое сообщение в очередь (`app/worker.py`).
  В режиме `EVENT_BUS=none` недоступная БД — ошибка HTTP-запроса, повтор остаётся за отправителем;
- WebSocket при нескольких процессах API работает через fanout `oee.stream`;
- аналитика не грузит всю историю: фильтры по станку и датам, страницы `limit` (1–200) / `offset`,
  сводка только по возвращённой странице, границы видны в `total_shifts` / `returned_shifts` /
  `truncated` (`app/api/analytics.py`);
- переход на PostgreSQL — конфигурация, а не рефакторинг: диалектных запросов нет, типы времени
  абстрагированы, схема — Alembic;
- расчёт одной смены — O(размер смены), а не O(база).

## 6. Чего сознательно нет

Это такой же архитектурный выбор, как и то, что есть.

- **`modules/<домен>` по 4 файла** — церемония для 19 ручек.
- **Классы-репозитории** — `Session` уже единица работы; `queries.py` = SQL без правил.
- **DI-контейнер** — `Depends` + `dependency_overrides` уже он.
- **`ports.py` / `chain.py`** — порт это аргумент функции, цепочка фолбэка уже в `classifier.py`.
- **`import-linter`** — один AST-тест дешевле и без зависимости.
- **Async SQLAlchemy** — ADR 0007.
- **CQRS/Event Sourcing/слои «domain/application/infrastructure»** — домен здесь один файл формул.
