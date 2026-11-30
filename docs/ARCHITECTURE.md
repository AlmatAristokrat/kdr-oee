# Архитектура: модульный монолит

Целевая структура и правила. Основана на проверенном шаблоне `classgrid`:
`cmd/*` на каждый бинарь, вертикальные срезы `modules/<домен>`, `core` без бизнес-знаний,
Taskfile как единственный вход. Go-специфичные части шаблона (`cmd/*`, DI-контейнер, слой
репозиториев) заменены на конвенции FastAPI — сверка в разделе 2а.
Стек не меняем: FastAPI · SQLAlchemy 2.0 · Pydantic v2 · React.

## 1. Структура

```
backend/
  pyproject.toml              # зависимости, [project.scripts], конфиг ruff/mypy/pytest — один файл
  app/
    main.py                   # create_app(), lifespan, middleware, обработчики ошибок
    dependencies.py           # Annotated-зависимости: SessionDep, ClassifierDep, ApiKeyDep (конвенция FastAPI)
    routers.py                # агрегатор: include_router(...) по всем срезам
    core/                     # ТЕХНИЧЕСКАЯ ОБВЯЗКА. Никаких бизнес-знаний, не импортирует modules
      config.py               #   настройки из env/.env, валидация при старте
      db.py                   #   движок, сессия, PRAGMA (WAL/busy_timeout), pg-совместимость
      logging.py              #   JSON-логи, request-id
      errors.py               #   доменные исключения → единый конверт ответа
      security.py             #   X-API-Key на write-эндпоинты, author из ключа
      bus.py                  #   Publisher/Consumer: NullBus | RabbitBus
      clock.py                #   единственный источник «сейчас» (детерминизм в тестах)
    modules/                  # ВЕРТИКАЛЬНЫЕ СРЕЗЫ. Один срез = один бизнес-домен
      shifts/                 #   сменное задание, расчёт OEE
        router.py  service.py  queries.py  schemas.py  domain.py(oee)  errors.py
      stops/                  #   журнал остановок, карточка, решение мастера
      imports/                #   CSV → БД: валидация, upsert, журнал импортов
      ingest/                 #   живые события, привязка записей, WebSocket
        router.py service.py queries.py matching.py stream.py
      analytics/              #   сравнение станков, замедленные циклы
      ai/                     #   ПОРТЫ И АДАПТЕРЫ
        ports.py              #     Classifier, EvidenceAssessor (протоколы)
        rules.py embeddings.py llm.py chain.py
        prompts.py types.py
    cli/                      # исполняемые режимы: python -m app.cli.{seed,migrate,selfcheck}
    worker.py                 # python -m app.worker — консьюмер шины
  migrations/                 # alembic: единственный способ менять схему (baseline + ревизии)
  tests/
    unit/                     # чистые функции (oee, matching, rules) — без БД
    api/                      # TestClient по сценариям
    golden/                   # числа из кейса и S01: 76,00 %, 50 мин, 132 шт
    concurrency/              # гонки: импорт×поток, повтор события, кеш классификаций
frontend/                     # React + Vite, срезы features/*, api.ts как единственный клиент
deploy/                       # docker-compose(.prod).yml, Dockerfile'ы, nginx, rabbitmq
data/seed/S01/                # трекнутый набор для демо (синтетика из кейса)
docs/{PLAN,ARCHITECTURE,DEMO}.md, docs/adr/*
Taskfile.yml                  # единственный вход: setup/dev/test/lint/check/demo/migrate/seed
```

## 2. Правила слоёв

1. **`core` не знает о домене.** Обратный импорт запрещён. Проверяется тестом
   `tests/unit/test_layering.py` (AST-обход импортов).
2. **Срез пишет только свои таблицы.** Читать чужие — можно (SQL), менять — только через сервис владельца.
3. **Направление внутри среза:** `router → service → queries`. `router` не трогает БД,
   `queries.py` не содержит правил (тонкие функции поверх `Session`), `service` не знает про HTTP.
   **Классов-репозиториев не вводим:** в Python единица работы — это `Session`, обёртка вокруг неё — лишний слой.
4. **Чистая логика отдельно от ввода-вывода.** `oee.py`, `matching.py`, `rules.py` — функции без БД
   и без сети. Именно они дают воспроизводимость цифр на защите.
5. **ИИ подключается через `Depends`, а не через контейнер.** Адаптер выбирается в `app/dependencies.py`
   (`ClassifierDep = Annotated[Classifier, Depends(get_classifier)]`), тесты подменяют его через
   `app.dependency_overrides`. Порт `ai/ports.py` объявляет `Classifier`; правила, эмбеддинги и LLM —
   взаимозаменяемые адаптеры с общим `ClassificationResult`, порядок и фолбэк — в `ai/chain.py`.
6. **Время — только через `core.clock`.** Тесты не зависят от `datetime.now()`.
7. **Схема — только Alembic.** `create_all` допустим в тестах, не в рантайме.

## 2а. Соответствие конвенциям FastAPI

Официальная рекомендация для больших приложений ([bigger-applications](https://fastapi.tiangolo.com/tutorial/bigger-applications/)):
`app/main.py` + `app/dependencies.py` + `app/routers/*` + `include_router`. Сверяемся с ней так:

| Наше решение | Конвенция |
|---|---|
| `main.py` создаёт приложение, `routers.py` только собирает `include_router` | официально |
| `dependencies.py` с алиасами `SessionDep = Annotated[Session, Depends(get_session)]` | официально с 0.95; текущие 12 эндпоинтов на старом стиле `= Depends(...)` переводим сюда |
| `APIRouter(prefix=..., tags=..., responses=...)` в каждом срезе | официально |
| `pydantic-settings` в `core/config.py` | официально |
| `lifespan` вместо `@app.on_event` | официально |
| Alembic для схемы, `create_all` только в тестах | официально для прод-схемы |
| срезы `modules/<домен>/{router,schemas,service,queries}` | известная community-конвенция (fastapi-best-practices): официальный tutorial рассчитан на ~5 роутеров, дальше переходят на срезы |
| входные точки `python -m app.worker` / `app.cli.seed` + `[project.scripts]` | вместо Go-подобного `cmd/*.py` |
| нет самописного DI-контейнера | bootstrap в `dependencies.py` + `dependency_overrides`, без библиотеки |
| `pyproject.toml` + `uv.lock`, конфиг ruff/mypy/pytest в нём | современный Python вместо `requirements.txt` с `>=` |

Расхождения с официальным tutorial, которые считаем оправданными: роутеры лежат в доменных срезах,
а не в общей папке `routers/`; `schemas.py` у каждого среза, а не один файл на всё приложение.

## 3. Ключевые решения (ADR)

| # | Решение | Почему |
|---|---|---|
| 0001 | SQLite по умолчанию, PostgreSQL — сменой `DATABASE_URL` | пилот запускается одной командой; миграция на прод не требует кода |
| 0002 | `NO_SIGNAL` вычитается из планового времени, отдаём `coverage_pct`, `data_complete` | иначе простой связи засчитывается как работа; кейс требует показывать покрытие |
| 0003 | Кеш классификаций адресуется `input_hash`, а не «последней строкой» | устраняет гонку: устаревший результат не перетирает свежий |
| 0004 | Шина событий: `NullBus` в процессе, RabbitMQ по флагу | демо не зависит от брокера, архитектура выдерживает несколько воркеров |
| 0005 | Порты ИИ + цепочка правил → эмбеддинги → LLM | защита работает без сети и ключа, при этом модель применяется по-настоящему |
| 0006 | Приём идемпотентен по `(machine_id, shift_id, type, record_id, time)` | шлюзы OPC UA/EUROMAP доставляют at-least-once |
| 0007 | Категория мастера — append-only история, итог = последнее решение | требуется кейсом: «сохраните выбор и пересчитайте минуты» |

## 4. Модель данных

12 таблиц, время в UTC (`timestamptz`-совместимо), интервалы полуоткрытые `[start, end)`.

- Факты: `state_intervals`, `cycles`, `machine_messages`, `master_notes`, `quality_reports`, `planned_breaks`.
- План: `shifts` (PK `machine_id, shift_id`), `machines`.
- Люди и ИИ: `stop_classifications` (append-only + `input_hash`), `master_decisions` (append-only).
- Наблюдаемость: `import_runs` (источник, объёмы, предупреждения).

Индексы по `(machine_id, shift_id, время)` на всех фактах. Рост: одна смена считается целиком,
массовые вставки пачками, LLM вызывается один раз на остановку.

## 5. Как это отвечает на «выдержит рост объёма данных»

- приём отделён от расчёта (шина), воркеров можно масштабировать независимо от API;
- WebSocket-рассылка через fanout, а не через состояние процесса — работает при `--workers N`;
- расчёт смены — O(смена), агрегаты для списков выносятся в SQL;
- переход на PostgreSQL — конфигурация, а не рефакторинг (нет диалектных запросов).
