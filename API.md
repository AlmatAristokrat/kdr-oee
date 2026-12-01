# API OEE-системы — контракт для фронтенда

Базовый URL: `http://localhost:8000`. Все пути с префиксом `/api`. Swagger: <http://localhost:8000/docs>.
CORS открыт для `http://localhost:5173` (список — `CORS_ORIGINS` в `.env`).

Примеры ответов посчитаны на контрольной смене **S01 (TPA-01)**.

> Статус: контракт v1.0 — все эндпоинты реализованы и покрыты тестами (`cd backend && pytest`).

---

## Запуск бэкенда локально за 3 команды

Нужны `uv`, Node 20+ и Task 3.x (или те же шаги руками). Команды — из корня репозитория:

```bash
cp .env.example .env && uv sync
podman compose up -d postgres          # или свой PostgreSQL в DATABASE_URL
cd backend && ../.venv/bin/uvicorn app.main:app --reload --port 8000
```

Смена S01 уже в базе: `data/seed/S01` трекается в git и грузится при старте, если БД пустая.
Через Taskfile: `task setup && task dev`.

Архив участника распаковывается в `data/` (появятся `data/basic/S01` и `data/advanced`) и грузится
командой `cd backend && python -m app.importer data/basic/S01`.

Проверка: `curl http://localhost:8000/api/health`.
Без ключа LLM (`LLM_PROVIDER=none`) всё работает: причины остановок определяются правилами, в ответе `ai.source = "rules"`. Если LLM настроен, но недоступен, а заданы `EMBEDDINGS_*`, используется семантический fallback (`ai.source = "embeddings"`).

---

## Общие соглашения

| Что | Правило |
|---|---|
| Время | ISO 8601 со смещением завода: `2026-11-01T09:40:00+05:00`. Интервалы `[start, end)`: начало включено, конец исключён. |
| Длительности | `*_s` — секунды, `*_min` — минуты (число, может быть дробным). Минуты остановок считаются строго по границам STOP из журнала состояний. |
| Доли и проценты | `availability`, `performance`, `quality`, `oee` — **доля 0…1 без округления** (для расчётов). Поля `*_pct` — проценты с **4 знаками** (той же точностью сравнивается эталон кейса). Округление для людей делает только интерфейс. |
| Категории остановок | Ровно 4 значения: `"поломка"`, `"переналадка"`, `"ожидание сырья"`, `"иное"`. |
| Идентификаторы | `shift_id` (например `S01`) уникален в системе; `record_id` (`S01-D0`, `S01-A0`, `S01-N0`) — уникальный номер исходной записи. |
| Ошибки | Всегда JSON `{"detail": "<текст по-русски>", "errors": [...]?}`. `errors` — детали (необязательно). |

### Коды ошибок

| Код | Когда |
|---|---|
| `400` | Некорректные данные импорта (нет колонок, неверное время, `end ≤ start`, пересечение интервалов). Ничего не записано. |
| `401` | Не передан или неверен `X-API-Key` на пишущем эндпоинте — если `API_KEY` задан в настройках. |
| `404` | Смена / остановка / путь не найдены. |
| `409` | Конфликт: `shift_id` у двух станков (нужен `?machine_id=`), событие старше последней смены состояния, эмулятор уже запущен. |
| `413` | Слишком большая загрузка: тело больше `MAX_UPLOAD_BYTES`, больше 10 файлов или строк больше `MAX_IMPORT_ROWS`. |
| `415` | Неподдерживаемый `Content-Type` у импорта: нужен `application/json` с `path` или `multipart/form-data` с `files`. |
| `422` | Неверный формат запроса: недопустимая категория, плохой payload события, время события вне смены с допуском `EVENT_TIME_TOLERANCE_MIN`, пустой текст заметки. |
| `500` | Внутренняя ошибка. LLM-ошибки сюда **не** попадают — срабатывает fallback на правила. |
| `503` | База недоступна или схема не на последней миграции — отдаёт `/api/ready` и обработчик `OperationalError`. |

### Защита пишущих эндпоинтов

Если в настройках задан `API_KEY`, все `POST` требуют заголовок `X-API-Key`. Чтение остаётся
публичным: экран смены только читает. Пустой `API_KEY` — защита выключена (так работают демо и тесты).
При включённом ключе к имени мастера из тела добавляется метка `API_KEY_AUTHOR`: в истории
сохраняется `Имя (метка)`, а без имени — только метка. Имя — свободный текст и принимается на
доверии: ключ отмечает рабочее место, но не подтверждает личность. `VITE_API_KEY` попадает в
JS-бандл, поэтому ключ защищает сеть цеха, а не пользователей. Сравнение ключа — `secrets.compare_digest`.

Пример `422`:

```json
{
  "detail": "Недопустимая категория «авария». Допустимые: поломка, переналадка, ожидание сырья, иное",
  "errors": [{"loc": ["body", "category"], "msg": "Input should be 'поломка', 'переналадка', 'ожидание сырья' or 'иное'"}]
}
```

---

## Сводка эндпоинтов

| Метод | Путь | Назначение |
|---|---|---|
| GET | `/api/live` | Живость процесса: всегда `200`, БД не трогает |
| GET | `/api/ready` | Готовность: БД + миграции; `503`, если что-то не так |
| GET | `/api/health` | Сводка для человека: версия, БД, готовность модели |
| POST | `/api/import` | Загрузка CSV (файлы или путь), идемпотентно |
| GET | `/api/import/sources` | Наборы CSV в каталоге данных |
| GET | `/api/shifts` | Список смен |
| GET | `/api/shifts/{shift_id}/summary` | Экран смены: план/факт, OEE, минуты по причинам, исходные величины |
| GET | `/api/shifts/{shift_id}/timeline` | Интервалы состояний для таймлайна |
| GET | `/api/shifts/{shift_id}/stops` | Журнал остановок |
| GET | `/api/stops/{record_id}` | Карточка остановки |
| POST | `/api/stops/{record_id}/classify` | Перезапустить ИИ |
| POST | `/api/stops/{record_id}/decision` | Решение мастера |
| POST | `/api/stops/{record_id}/note` | Заметка мастера с экрана (переклассифицирует остановку) |
| POST | `/api/events` | Приём события от эмулятора |
| POST | `/api/simulate` | Запустить эмулятор на сервере (кнопка «Прогон смены») |
| GET | `/api/simulate` | Идёт ли прогон: `{running, exit_code}` |
| WS | `/ws/shifts/{shift_id}` | Живые события смены |
| POST | `/api/shifts/{shift_id}/reset` | Очистить факты смены перед прогоном эмулятора |
| GET | `/api/analytics/machines` | Сравнение станков |
| GET | `/api/shifts/{shift_id}/slow-cycles` | Замедленные циклы (потери производительности) |

---

## GET /api/health

Сводка для человека и для проверки после деплоя. В отличие от `/api/ready`, отвечает `200` даже
при недоступной БД (в теле будет `"db": "error: …"`) — так экран успевает показать причину.

```bash
curl http://localhost:8000/api/health
```

```json
{"status": "ok", "version": "0.1.0", "db": "ok", "llm_provider": "anthropic", "llm_model": "claude-opus-5-5", "llm_ready": true, "embeddings_model": "text-1024", "embeddings_ready": true}
```

---

## GET /api/live и GET /api/ready

Две разные проверки, и путать их нельзя: `/live` отвечает на вопрос «процесс жив», `/ready` —
«можно ли отправлять трафик». Именно `/api/ready` стоит в healthcheck docker-compose.

```bash
curl -s localhost:8000/api/live     # 200 всегда, БД не трогает
curl -s localhost:8000/api/ready    # 200 или 503
```

```json
{"status": "ok", "version": "0.1.0", "db": "ok", "migrations": "0003", "migrations_head": "0003", "llm_provider": "anthropic", "llm_ready": true, "embeddings_ready": false}
```

`/api/live` отдаёт только `{"status": "ok", "version": "0.1.0"}` и не обращается к БД.

`503` (и `"status": "unavailable"`) — если не проходит `SELECT 1` или ревизия Alembic не совпадает
с head. Недоступная модель — это `llm_ready: false`, но **не** `503`: без модели система работает
на правилах.

---

## POST /api/simulate и GET /api/simulate

Запускает эмулятор ТПА на сервере отдельным процессом: события идут тем же путём, что у шлюза
сбора данных, поэтому экран обновляется по WebSocket без терминала на защите.

```bash
curl -X POST 'localhost:8000/api/simulate?shift_id=S01&speed=600'   # ответ приходит сразу
curl -s localhost:8000/api/simulate                                  # {"running": true, "exit_code": null}
```

```json
{"started": true, "shift_id": "S01", "speed": 600.0, "url": "http://localhost:8000"}
```

Смена S01 при `speed=600` проигрывается примерно за 48 секунд. Второй одновременный запуск — `409`, `speed ≤ 0` — `422`.

---

## POST /api/import

Загружает набор CSV. Повторная загрузка тех же файлов **не дублирует** записи: строки обновляются по ключам (см. таблицу). Импорт атомарный: при любой ошибке валидации ничего не записывается. Можно грузить неполный набор: например, только `notes.csv` при переносе журнала мастера. Смена, на которую ссылаются строки, должна уже быть в БД или в этой же загрузке.

**Классификация сразу при импорте.** После записи данных ИИ размечает остановки затронутых смен, и результат кешируется, поэтому экран смены открывается мгновенно. Повторно ИИ вызывается только для тех остановок, у которых изменились исходные данные: границы STOP, привязанное сообщение или заметка. Повторный импорт тех же файлов модель не вызывает (`classified: 0`). Если LLM недоступен, срабатывают правила, и импорт не падает. Параметр `?classify=false` отключает классификацию (например, для быстрой массовой загрузки). Классифицировать вживую на защите — `POST /api/stops/{record_id}/classify?force=true`.

| Файл | Ключ upsert |
|---|---|
| `shifts.csv` | `(machine_id, shift_id)` |
| `planned_breaks.csv` | `(machine_id, shift_id, start)` |
| `states.csv` | `record_id` |
| `messages.csv` | `record_id` |
| `notes.csv` | `record_id` |
| `quality.csv` | `(machine_id, shift_id)` |
| `cycles.csv` | `(machine_id, shift_id, cycle_no)` |

**Вариант А — файлы** (`multipart/form-data`, поле `files` повторяется; имя файла определяет тип):

```bash
curl -X POST http://localhost:8000/api/import \
  -F "files=@data/basic/S01/shifts.csv" -F "files=@data/basic/S01/planned_breaks.csv" \
  -F "files=@data/basic/S01/states.csv" -F "files=@data/basic/S01/messages.csv" \
  -F "files=@data/basic/S01/notes.csv"  -F "files=@data/basic/S01/quality.csv" \
  -F "files=@data/basic/S01/cycles.csv"
```

**Вариант Б — путь на сервере** (`application/json`; путь от корня проекта, только внутри `DATA_DIR`):

```bash
curl -X POST http://localhost:8000/api/import \
  -H "Content-Type: application/json" -d '{"path": "data/basic/S01"}'
```

Ответ `200` (первая загрузка S01):

```json
{
  "source": "data/basic/S01",
  "shifts": ["S01"],
  "files": {
    "shifts":         {"rows": 1,   "inserted": 1,   "updated": 0},
    "planned_breaks": {"rows": 1,   "inserted": 1,   "updated": 0},
    "states":         {"rows": 7,   "inserted": 7,   "updated": 0},
    "messages":       {"rows": 2,   "inserted": 2,   "updated": 0},
    "notes":          {"rows": 2,   "inserted": 2,   "updated": 0},
    "quality":        {"rows": 1,   "inserted": 1,   "updated": 0},
    "cycles":         {"rows": 720, "inserted": 720, "updated": 0}
  },
  "classification": {"stops_total": 2, "classified": 2, "cached": 0, "by_source": {"llm": 2, "rules": 0}},
  "warnings": []
}
```

При повторной загрузке те же `rows`, `inserted: 0`, `updated` = `rows`, а в `classification` — `"classified": 0, "cached": 2`.

Предупреждения не блокируют импорт. Пример:

```json
"warnings": [
  {"code": "cycles_mismatch", "file": "cycles.csv", "machine_id": "TPA-01", "shift_id": "S01",
   "message": "Сумма produced по циклам (1438) не совпадает со сводкой качества (1440)"}
]
```

Ошибка `400`:

```json
{
  "detail": "Импорт отклонён: 2 ошибки, данные не записаны",
  "errors": [
    {"code": "missing_columns", "file": "states.csv", "row": null, "message": "Нет обязательных колонок: state"},
    {"code": "end_not_after_start", "file": "notes.csv", "row": 3, "message": "end (09:41) должен быть позже start (10:10)"}
  ]
}
```

`row` — номер строки в файле (заголовок — строка 1).

---

## GET /api/import/sources

Наборы CSV, найденные в `DATA_DIR`: экран импорта показывает их вместо ручного ввода пути. Эталонный `data/seed/S01` идёт первым; наборы с одинаковыми сменами и станками показываются один раз.

```bash
curl http://localhost:8000/api/import/sources
```

```json
[
  {"path": "data/seed/S01", "shift_ids": ["S01"], "machine_ids": ["TPA-01"], "has_cycles": true},
  {"path": "data/advanced/S10", "shift_ids": ["S10"], "machine_ids": ["TPA-01"], "has_cycles": true}
]
```

`has_cycles` — есть ли `cycles.csv`: без него детализация по медленным циклам недоступна.

---

## GET /api/shifts

Параметр: `machine_id` (необязательно) — фильтр по станку.

```bash
curl http://localhost:8000/api/shifts
```

```json
[
  {
    "machine_id": "TPA-01",
    "shift_id": "S01",
    "product": "Корпус",
    "start": "2026-11-01T08:00:00+05:00",
    "end": "2026-11-01T16:00:00+05:00",
    "oee": 0.76,
    "oee_pct": 76.0,
    "data_complete": true,
    "coverage_pct": 100.0
  }
]
```

---

## GET /api/shifts/{shift_id}/summary

Экран смены. Здесь всё, чтобы объяснить расчёт жюри: исходные величины с единицами (`inputs`) и формулы с подставленными числами (`calculation`).

Параметр `machine_id` нужен, только если `shift_id` есть у нескольких станков.

```bash
curl http://localhost:8000/api/shifts/S01/summary
```

```json
{
  "machine_id": "TPA-01",
  "shift_id": "S01",
  "product": "Корпус",
  "start": "2026-11-01T08:00:00+05:00",
  "end": "2026-11-01T16:00:00+05:00",
  "target_good": 1500,
  "good": 1368,
  "produced": 1440,
  "rejected": 72,
  "shortfall": 132,
  "theoretical_max": 1800.0,
  "lost_pieces_downtime": 200.0,
  "quality_scope": "whole_shift",
  "shift_duration_min": 480.0,
  "break_min": 30.0,
  "planned_min": 450.0,
  "observed_planned_min": 450.0,
  "downtime_min": 50.0,
  "run_min": 400.0,
  "availability": 0.8888888888888888,
  "performance": 0.9,
  "quality": 0.95,
  "oee": 0.7599999999999999,
  "availability_pct": 88.89,
  "performance_pct": 90.0,
  "quality_pct": 95.0,
  "oee_pct": 76.0,
  "stops_count": 2,
  "minutes_by_reason": {
    "поломка": 30.0,
    "переналадка": 0.0,
    "ожидание сырья": 20.0,
    "иное": 0.0
  },
  "unclassified_min": 0.0,
  "coverage_pct": 100.0,
  "no_signal_min": 0.0,
  "data_complete": true,
  "cycles_produced": 1440,
  "cycles_match_quality": true,
  "inputs": {
    "planned_seconds": {
      "value": 27000.0,
      "unit": "с",
      "label": "Плановое время (перерыв уже вычтен)"
    },
    "no_signal_s": {
      "value": 0,
      "unit": "с",
      "label": "Нет связи (исключено из расчёта)"
    },
    "observed_planned_s": {
      "value": 27000.0,
      "unit": "с",
      "label": "Наблюдаемое плановое время = плановое − нет связи"
    },
    "downtime_s": {
      "value": 3000.0,
      "unit": "с",
      "label": "Простои STOP"
    },
    "run_time_s": {
      "value": 24000.0,
      "unit": "с",
      "label": "Время работы = плановое − простои"
    },
    "ideal_cycle_s": {
      "value": 30.0,
      "unit": "с",
      "label": "Идеальный цикл"
    },
    "active_cavities": {
      "value": 2,
      "unit": "шт",
      "label": "Активные гнёзда"
    },
    "ideal_time_per_piece_s": {
      "value": 15.0,
      "unit": "с/шт",
      "label": "Идеальное время на изделие = цикл / гнёзда"
    },
    "ideal_time_s": {
      "value": 21600.0,
      "unit": "с",
      "label": "Идеальное время на весь выпуск"
    },
    "produced": {
      "value": 1440,
      "unit": "шт",
      "label": "Выпуск всего"
    },
    "rejected": {
      "value": 72,
      "unit": "шт",
      "label": "Брак"
    },
    "lost_pieces_downtime": {
      "value": 200.0,
      "unit": "шт",
      "label": "Потери выпуска из-за простоев"
    },
    "good": {
      "value": 1368,
      "unit": "шт",
      "label": "Годные = выпуск − брак"
    }
  },
  "calculation": [
    "Плановое время: 27000 с = 450 мин (смена 480 мин − перерыв 30 мин)",
    "Время работы: 450 − 50 = 400 мин",
    "Доступность = 400 / 450 = 88,89 %",
    "Производительность = 15 с/шт × 1440 шт / 24000 с = 21600 / 24000 = 90,00 %",
    "Качество = 1368 / 1440 = 95,00 %",
    "OEE = 0,8889 × 0,9000 × 0,9500 = 76,00 %",
    "Теоретический максимум = 27000 с / 15 с/шт = 1800 шт",
    "Недовыпуск = max(0, 1500 − 1368) = 132 шт"
  ]
}
```

Поля:

- `minutes_by_reason` — всегда 4 ключа. Остановка учитывается по `final_category`: решение мастера, а если его нет — категория ИИ. Сумма `minutes_by_reason` + `unclassified_min` = `downtime_min`.
- `lost_pieces_downtime` — сколько изделий «съел» простой по идеальному циклу: `(downtime_s / (ideal_cycle_s / active_cavities))`. Для S01 это `3000 с / 15 с = 200 шт` — ровно та формулировка кейса («минута простоя — 4 несделанных изделия»). Вместе с потерями на медленных циклах (`GET /api/shifts/{id}/slow-cycles → lost_pieces_equiv`) даёт разложение максимума: `1368 годных + 72 брак + 200 простой + 160 циклы = 1800`.
- `data_complete = false`, если в плановом времени есть `NO_SIGNAL`. Тогда `coverage_pct < 100`, а `observed_planned_min = planned_min − no_signal_min`. Доступность и производительность считаются по наблюдаемой части смены (правило описано в README → «Допущения»). Фронту стоит показать плашку «Неполные данные: покрытие 77,78 %».
- Остановки классифицируются при импорте, поэтому `summary` и `stops` только читают кеш и ИИ не вызывают. `unclassified_min > 0` бывает только после импорта с `?classify=false` или для STOP, пришедших от эмулятора и ещё не закрытых.

---

## GET /api/shifts/{shift_id}/timeline

Параметр `machine_id` — как у `summary`.

```bash
curl http://localhost:8000/api/shifts/S01/timeline
```

```json
{
  "machine_id": "TPA-01",
  "shift_id": "S01",
  "start": "2026-11-01T08:00:00+05:00",
  "end": "2026-11-01T16:00:00+05:00",
  "intervals": [
    {"record_id": "S01-R0", "state": "RUN",   "start": "2026-11-01T08:00:00+05:00", "end": "2026-11-01T09:40:00+05:00", "duration_min": 100.0},
    {"record_id": "S01-D0", "state": "STOP",  "start": "2026-11-01T09:40:00+05:00", "end": "2026-11-01T10:10:00+05:00", "duration_min": 30.0},
    {"record_id": "S01-R1", "state": "RUN",   "start": "2026-11-01T10:10:00+05:00", "end": "2026-11-01T11:50:00+05:00", "duration_min": 100.0},
    {"record_id": "S01-B",  "state": "BREAK", "start": "2026-11-01T11:50:00+05:00", "end": "2026-11-01T12:20:00+05:00", "duration_min": 30.0},
    {"record_id": "S01-R2", "state": "RUN",   "start": "2026-11-01T12:20:00+05:00", "end": "2026-11-01T14:00:00+05:00", "duration_min": 100.0},
    {"record_id": "S01-D2", "state": "STOP",  "start": "2026-11-01T14:00:00+05:00", "end": "2026-11-01T14:20:00+05:00", "duration_min": 20.0},
    {"record_id": "S01-R3", "state": "RUN",   "start": "2026-11-01T14:20:00+05:00", "end": "2026-11-01T16:00:00+05:00", "duration_min": 100.0}
  ],
  "messages": [
    {"record_id": "S01-A0", "time": "2026-11-01T09:40:07+05:00", "text": "Зафиксировано падение давления в контуре"},
    {"record_id": "S01-A2", "time": "2026-11-01T14:00:07+05:00", "text": "Нижний уровень в бункере"}
  ],
  "notes": [
    {"record_id": "S01-N0", "start": "2026-11-01T09:41:00+05:00", "end": "2026-11-01T10:10:00+05:00", "text": "Устранили течь, после проверки запустились."},
    {"record_id": "S01-N2", "start": "2026-11-01T14:01:00+05:00", "end": "2026-11-01T14:20:00+05:00", "text": "Гранулу подвезли только к концу остановки."}
  ]
}
```

`state` ∈ `RUN | STOP | BREAK | NO_SIGNAL`. В живом режиме у последнего интервала может быть `"end": null`: состояние ещё длится.

---

## GET /api/shifts/{shift_id}/stops

Параметр `machine_id` — как у `summary`.

```bash
curl http://localhost:8000/api/shifts/S01/stops
```

```json
[
  {
    "record_id": "S01-D0",
    "start": "2026-11-01T09:40:00+05:00",
    "end": "2026-11-01T10:10:00+05:00",
    "duration_min": 30.0,
    "ai_category": "поломка",
    "final_category": "поломка",
    "decided_by_master": false,
    "needs_clarification": false
  },
  {
    "record_id": "S01-D2",
    "start": "2026-11-01T14:00:00+05:00",
    "end": "2026-11-01T14:20:00+05:00",
    "duration_min": 20.0,
    "ai_category": "ожидание сырья",
    "final_category": "ожидание сырья",
    "decided_by_master": false,
    "needs_clarification": false
  }
]
```

---

## GET /api/stops/{record_id}

Карточка остановки: обе исходные записи, вывод ИИ, решение мастера и история решений.

```bash
curl http://localhost:8000/api/stops/S01-D0
```

```json
{
  "record_id": "S01-D0",
  "machine_id": "TPA-01",
  "shift_id": "S01",
  "start": "2026-11-01T09:40:00+05:00",
  "end": "2026-11-01T10:10:00+05:00",
  "duration_s": 1800,
  "duration_min": 30.0,

  "machine_message": {
    "record_id": "S01-A0",
    "time": "2026-11-01T09:40:07+05:00",
    "text": "Зафиксировано падение давления в контуре"
  },
  "extra_messages": [],
  "master_note": {
    "record_id": "S01-N0",
    "start": "2026-11-01T09:41:00+05:00",
    "end": "2026-11-01T10:10:00+05:00",
    "text": "Устранили течь, после проверки запустились.",
    "overlap_min": 29.0,
    "author": null,
    "source": "import"
  },

  "ai": {
    "category": "поломка",
    "confidence": 0.93,
    "explanation": "Станок сообщил о падении давления в контуре (S01-A0), мастер устранял течь (S01-N0) — это неисправность оборудования.",
    "evidence_ids": ["S01-A0", "S01-N0"],
    "needs_clarification": false,
    "clarification_question": null,
    "source": "llm",
    "model": "claude-opus-5-5",
    "classified_at": "2026-11-28T18:02:11+05:00"
  },

  "master_decision": null,
  "decision_history": [],
  "final_category": "поломка",
  "categories": ["поломка", "переналадка", "ожидание сырья", "иное"]
}
```

Поля:

- `machine_message` — сообщение контроллера, у которого `time` попадает в `[start, end)` этой остановки. Если таких несколько, здесь первое по времени, остальные в `extra_messages`. Если нет ни одного — `null`.
- `master_note` — заметка мастера с наибольшим пересечением интервала с остановкой (`overlap_min`). Если пересечений нет — `null`. `source` — `import` (CSV), `event` (шлюз/эмулятор) или `screen` (написана на экране); `author` есть только у заметки с экрана, у остальных `null`. При равном перекрытии заметка с экрана главнее.
- `ai.source`: `"llm"` — ответила языковая модель; `"embeddings"` — семантический fallback по эмбеддингам; `"rules"` — правила по ключевым словам (LLM не настроен, недоступен, а эмбеддинги не заданы или тоже недоступны).
- `ai.needs_clarification = true`, если записи противоречат друг другу, одной из них нет или заметка неинформативна. Тогда в `clarification_question` лежит вопрос мастеру, а `category` — наиболее вероятная категория с пониженной `confidence`. UI стоит подсветить такую остановку.
- `ai` может быть `null` только если остановку ещё не классифицировали (импорт с `?classify=false` или открытый STOP от эмулятора). Тогда UI показывает кнопку «Классифицировать» → `POST /api/stops/{record_id}/classify`.
- `final_category` = `master_decision.category`, если решение мастера есть, иначе `ai.category`.

Пример карточки с противоречием (S04-D2, advanced):

```json
"ai": {
  "category": "поломка",
  "confidence": 0.55,
  "explanation": "Станок сообщил о срабатывании защиты гидронасоса (S04-A2), но в журнале мастера указано ожидание материала (S04-N2) — записи противоречат друг другу.",
  "evidence_ids": ["S04-A2", "S04-N2"],
  "needs_clarification": true,
  "clarification_question": "Остановка была из-за защиты гидронасоса или из-за отсутствия материала?",
  "source": "llm",
  "model": "claude-opus-5-5",
  "classified_at": "2026-11-28T18:05:40+05:00"
}
```

---

## POST /api/stops/{record_id}/classify

Кнопка «Переклассифицировать». Без `force` возвращает кешированный результат, если он есть. С `force=true` всегда вызывает модель заново: так на защите можно показать вызов LLM вживую. Новый результат сохраняется, старые остаются в истории БД. Решение мастера при этом не сбрасывается: `final_category` по-прежнему берётся из него.

```bash
curl -X POST "http://localhost:8000/api/stops/S01-D0/classify?force=true"
```

Ответ `200` — полная карточка остановки (как в `GET /api/stops/{record_id}`).

---

## POST /api/stops/{record_id}/decision

Мастер подтверждает или исправляет категорию. Каждое решение сохраняется отдельной записью (история не перезаписывается), актуальное — последнее. Длительность остановки, `downtime_min` и OEE от категории **не зависят**. Меняется только `minutes_by_reason`.

Тело:

| Поле | Тип | Обязательно | Описание |
|---|---|---|---|
| `category` | string | да | одна из 4 категорий |
| `comment` | string | нет | комментарий мастера |
| `author` | string | нет | кто принял решение (по умолчанию `"мастер"`); при заданном `API_KEY` сервер сохранит `Имя (метка API_KEY_AUTHOR)` |

Демо-сценарий: мастер меняет S01-D0 с «поломка» на «иное».

```bash
curl -X POST http://localhost:8000/api/stops/S01-D0/decision \
  -H "Content-Type: application/json" \
  -d '{"category": "иное", "comment": "Течь из-за неплотно затянутого соединения после ТО"}'
```

Ответ `200`:

```json
{
  "stop": {
    "record_id": "S01-D0",
    "machine_id": "TPA-01",
    "shift_id": "S01",
    "start": "2026-11-01T09:40:00+05:00",
    "end": "2026-11-01T10:10:00+05:00",
    "duration_s": 1800,
    "duration_min": 30.0,
    "machine_message": {"record_id": "S01-A0", "time": "2026-11-01T09:40:07+05:00", "text": "Зафиксировано падение давления в контуре"},
    "extra_messages": [],
    "master_note": {"record_id": "S01-N0", "start": "2026-11-01T09:41:00+05:00", "end": "2026-11-01T10:10:00+05:00", "text": "Устранили течь, после проверки запустились.", "overlap_min": 29.0, "author": null, "source": "import"},
    "ai": {
      "category": "поломка", "confidence": 0.93,
      "explanation": "Станок сообщил о падении давления в контуре (S01-A0), мастер устранял течь (S01-N0) — это неисправность оборудования.",
      "evidence_ids": ["S01-A0", "S01-N0"], "needs_clarification": false, "clarification_question": null,
      "source": "llm", "model": "claude-opus-5-5", "classified_at": "2026-11-28T18:02:11+05:00"
    },
    "master_decision": {
      "category": "иное",
      "comment": "Течь из-за неплотно затянутого соединения после ТО",
      "author": "мастер",
      "decided_at": "2026-11-28T18:10:03+05:00"
    },
    "decision_history": [
      {"category": "иное", "comment": "Течь из-за неплотно затянутого соединения после ТО", "author": "мастер", "decided_at": "2026-11-28T18:10:03+05:00"}
    ],
    "final_category": "иное",
    "categories": ["поломка", "переналадка", "ожидание сырья", "иное"]
  },
  "shift": {
    "shift_id": "S01",
    "downtime_min": 50.0,
    "oee": 0.76,
    "oee_pct": 76.0,
    "minutes_by_reason": {"поломка": 0.0, "переналадка": 0.0, "ожидание сырья": 20.0, "иное": 30.0},
    "unclassified_min": 0.0
  }
}
```

`decision_history` отсортирована от новых к старым. Ошибки: `404` — нет такой остановки (или `record_id` не STOP), `422` — недопустимая категория.

---

## POST /api/stops/{record_id}/note

Мастер дописывает заметку к уже завершённой остановке — это тот самый путь, которым бумажный журнал заменится экраном. Заметка покрывает интервал самой остановки и становится доводом для ИИ: ответ сразу содержит переклассифицированную карточку.

```bash
curl -X POST localhost:8000/api/stops/S01-D0/note \
  -H "Content-Type: application/json" -H "X-API-Key: $API_KEY" \
  -d '{"text": "Течь из-под неплотно затянутого соединения, подтянули", "author": "Иванов А."}'
```

Тело запроса:

```json
{"text": "Течь из-под неплотно затянутого соединения, подтянули", "author": "Иванов А."}
```

Ответ — `StopCard`, как у `classify` и `decision`: в `master_note` новая заметка, в `ai.explanation` обновлённое объяснение, `evidence_ids` содержит её `record_id`.

Как это работает:

- `record_id` заметки — `<record_id остановки>-MN<n>`, поэтому новые записи не могут столкнуться с импортированными (`S01-N0`).
- Журнал заметок append-only: старая заметка не удаляется. Доводом становится заметка с наибольшим перекрытием; при равном перекрытии главнее заметка с экрана (см. `app/matching.py`).
- Переклассификация идёт без `force`: меняется `input_hash`, поэтому вердикт пересчитывается, а при неизменном тексте повторного вызова модели не будет.
- Автор — имя из тела; при заданном `API_KEY` к нему добавляется метка: `Имя (метка)`, без имени — только метка. Имя принимается на доверии.
- `source` новой заметки — `screen`; `reset` такие заметки не удаляет (см. ADR 0009).

Ошибки: `404` — нет такой остановки; `409` — остановка ещё идёт (заметка объясняет завершённый интервал); `422` — текст пустой или длиннее 2000 символов; `401` — если `API_KEY` задан и заголовка нет.

---

## Эмулятор: POST /api/events и WS /ws/shifts/{shift_id}

Эмулятор воспроизводит смену в ускоренном времени и шлёт события **по одному в порядке возникновения**. События пишутся в те же таблицы, что и импорт CSV, поэтому `summary`, `stops`, `timeline` и карточки остановок обновляются сами. ИИ классифицирует остановку в фоне: когда STOP закрылся и когда пришли сообщение или заметка.

Эталонный эмулятор на Python уже есть, его можно запускать на защите или взять за образец:

```bash
cd backend
python -m app.emulator data/basic/S01 --speed 600    # 8 ч смены ≈ 48 с; --speed 0 — без пауз
```

### Подготовка прогона

1. Загрузить сменное задание: `POST /api/import?classify=false` с файлами `shifts.csv` и `planned_breaks.csv`.
2. Очистить факты смены: `POST /api/shifts/S01/reset`. Удаляются states, cycles, messages, quality, импортированные и событийные заметки, кеш классификаций; сменное задание, перерывы, решения мастера и заметки с экрана остаются.

Параметр `machine_id` — как у `summary`. Решения мастера и заметки с экрана (`source=screen`) в `deleted` не попадают: они остаются.

```bash
curl -X POST http://localhost:8000/api/shifts/S01/reset
```

```json
{"shift_id": "S01", "deleted": {"stop_classifications": 2, "states": 7, "cycles": 720, "messages": 2, "notes": 2, "quality": 1}}
```

### Формат события

```json
{"type": "state" | "cycle" | "message" | "note" | "quality",
 "machine_id": "TPA-01", "shift_id": "S01",
 "time": "<ISO 8601 со смещением, момент события>",
 "payload": {...}}
```

| type | time | payload | Откуда в CSV |
|---|---|---|---|
| `state` | начало интервала | `{"record_id": "S01-D0", "state": "STOP"}` | `states.csv`: событие на `start` каждой строки. Предыдущий открытый интервал закрывается этим `time`. |
| `state` (конец смены) | конец смены | `{"state": "END"}` | `shifts.csv`, `end`. Закрывает последний интервал. |
| `cycle` | конец цикла | `{"cycle_no": 1, "duration_s": 30, "produced": 2}` | `cycles.csv`, время `end` |
| `message` | время сообщения | `{"record_id": "S01-A0", "message": "Зафиксировано падение давления в контуре"}` | `messages.csv` |
| `note` | конец заметки (когда мастер её записал) | `{"record_id": "S01-N0", "start": "2026-11-01T09:41:00+05:00", "end": "2026-11-01T10:10:00+05:00", "comment": "Устранили течь, после проверки запустились."}` | `notes.csv`, событие на `end` |
| `quality` | конец смены | `{"scope": "whole_shift", "produced": 1440, "rejected": 72}` | `quality.csv` |

`state` принимает `RUN | STOP | BREAK | NO_SIGNAL | END`. Если `record_id` не передан, сервер его сгенерирует.

**Порядок при одинаковом `time`:** `cycle` → `state` (включая `END`) → `message` → `note` → `quality`. Цикл, закончившийся ровно в 09:40:00, относится к работе до остановки.

**Окно времени.** Время события проверяется для всех пяти типов: оно должно лежать внутри своей смены с допуском `EVENT_TIME_TOLERANCE_MIN` (по умолчанию 60 мин), иначе `422`. Для `quality` проверяется только нижняя граница — сводка ОТК приходит после конца смены. Событие старше последней смены состояния — `409`.

Повторная отправка того же события идемпотентна: ключи те же, что при импорте.

Пример — событие начала первой остановки:

```bash
curl -X POST http://localhost:8000/api/events -H "Content-Type: application/json" -d '{
  "type": "state", "machine_id": "TPA-01", "shift_id": "S01",
  "time": "2026-11-01T09:40:00+05:00", "payload": {"record_id": "S01-D0", "state": "STOP"}}'
```

Ответ `200` — живые показатели на момент `time`. В режиме `EVENT_BUS=rabbitmq` событие применяет воркер, поэтому здесь последний известный снимок, а актуальные цифры придут по WebSocket.

```json
{
  "accepted": true,
  "live": {
    "machine_id": "TPA-01",
    "shift_id": "S01",
    "as_of": "2026-11-01T09:40:00+05:00",
    "current_state": "STOP",
    "current_record_id": "S01-D0",
    "current_state_since": "2026-11-01T09:40:00+05:00",
    "produced": 360,
    "cycles_count": 180,
    "downtime_min": 0.0,
    "run_min": 100.0,
    "no_signal_min": 0.0,
    "stops_count": 1,
    "availability_so_far": 1.0
  }
}
```

`produced` — выпуск по циклам на текущий момент (годные станут известны после события `quality`), `downtime_min` — закрытые и текущая остановки. После `END` поле `current_state` = `null`.

Ошибки: `404` — смены нет (сначала загрузите `shifts.csv`); `409` — событие старше последней смены состояния; `422` — неверный формат, время без смещения, время события вне смены с допуском `EVENT_TIME_TOLERANCE_MIN`, плохой payload.

### WebSocket `/ws/shifts/{shift_id}`

```js
const ws = new WebSocket("ws://localhost:8000/ws/shifts/S01");
ws.onmessage = (e) => { const msg = JSON.parse(e.data); /* msg.type: "snapshot" | "event" */ };
```

- при подключении сервер присылает `{"type": "snapshot", "live": {...}}`;
- затем на каждое событие — `{"type": "event", "event": {<как в POST>}, "live": {...}}`;
- если смены нет, соединение закрывается с кодом `4404`.

Совет для UI: не перерисовывать весь экран на каждый `cycle`, а обновлять счётчик выпуска. Таймлайн и журнал остановок перезагружать (`GET /timeline`, `GET /stops`) на событиях `state`, `message`, `note`.

Контроль после прогона S01: первая остановка начинается в 09:40, итоговый `produced` = 1440, `summary` даёт простой 50 мин и OEE 76 %.

---

## Аналитика

### GET /api/analytics/machines

Сравнение станков: средние OEE и составляющие по сменам, суммарный недовыпуск и простой, минуты по причинам (с учётом решений мастера), неполные смены.

**Средние считаются по возвращённой странице смен, а не по всей истории.** Работа ограничена: `limit` (1–200, по умолчанию 50) и `offset`; фильтры `machine_id`, `date_from`, `date_to` (дата или дата-время, сравнивается с `Shift.start`; одна дата в `date_to` включает весь день). Сколько смен подошло под фильтры — в `total_shifts`, сколько посчитано и вернулось — в `returned_shifts`, признак неполной выборки — `truncated`. Расчёт смены выполняется только для строк, попавших в страницу.

```bash
curl 'http://localhost:8000/api/analytics/machines?machine_id=TPA-01&date_from=2026-11-01&limit=2'
curl 'http://localhost:8000/api/analytics/machines?offset=50&limit=50'
```

Пример (доли округлены для краткости, в ответе — без округления):

```jsonc
[
  {
    "machine_id": "TPA-01",
    "products": [
      "Корпус"
    ],
    "shifts_count": 2,
    "total_shifts": 5,
    "returned_shifts": 2,
    "truncated": true,
    "avg_oee": 0.7844,
    "avg_availability": 0.8924,
    "avg_performance": 0.904,
    "avg_quality": 0.9724,
    "avg_oee_pct": 78.44,
    "total_target_good": 7500,
    "total_good": 7060,
    "total_shortfall": 440,
    "total_downtime_min": 242.0,
    "minutes_by_reason": {
      "поломка": 87.0,
      "переналадка": 0.0,
      "ожидание сырья": 95.0,
      "иное": 60.0
    },
    "incomplete_shifts": [],
    "shifts": [  // фрагмент: 2 из 5 смен
      {
        "shift_id": "S01",
        "product": "Корпус",
        "start": "2026-11-01T08:00:00+05:00",
        "oee": 0.76,
        "availability": 0.8889,
        "performance": 0.9,
        "quality": 0.95,
        "oee_pct": 76.0,
        "good": 1368,
        "target_good": 1500,
        "shortfall": 132,
        "downtime_min": 50.0,
        "data_complete": true,
        "coverage_pct": 100.0
      },
      {
        "shift_id": "S03",
        "product": "Корпус",
        "start": "2026-11-02T08:00:00+05:00",
        "oee": 0.8039,
        "availability": 0.9111,
        "performance": 0.9024,
        "quality": 0.9777,
        "oee_pct": 80.39,
        "good": 1447,
        "target_good": 1500,
        "shortfall": 53,
        "downtime_min": 40.0,
        "data_complete": true,
        "coverage_pct": 100.0
      }
    ]
  },
  {"machine_id": "TPA-02", "...": "..."}
]
```

### GET /api/shifts/{shift_id}/slow-cycles

Циклы с `duration_s > ideal_cycle_s × ratio` — потери производительности. `ratio` по умолчанию берётся из `SLOW_CYCLE_RATIO` (1.2), параметр `?ratio=` (> 1) его переопределяет. `machine_id` — как у `summary`.
- `periods` — подряд идущие медленные циклы, их удобно показать на таймлайне;
- `lost_pieces_equiv` — сколько изделий можно было сделать за потерянное время при идеальном цикле;
- `performance_loss_s` — вся потеря производительности смены (run_time − идеальное время).

В S01 медленные циклы объясняют её целиком: 2400 с = 160 шт, отсюда производительность 90 %.

```bash
curl http://localhost:8000/api/shifts/S01/slow-cycles
```

```jsonc
{
  "shift_id": "S01",
  "ideal_cycle_s": 30.0,
  "ratio": 1.2,
  "threshold_s": 36.0,
  "cycles_total": 720,
  "slow_cycles_count": 240,
  "lost_seconds": 2400.0,
  "lost_pieces_equiv": 160.0,
  "performance_loss_s": 2400.0,
  "periods": [
    {
      "from_cycle": 88,
      "to_cycle": 147,
      "start": "2026-11-01T08:43:30+05:00",
      "end": "2026-11-01T09:23:30+05:00",
      "cycles": 60,
      "avg_duration_s": 40.0,
      "lost_s": 600.0
    },
    {
      "from_cycle": 265,
      "to_cycle": 324,
      "start": "2026-11-01T10:52:00+05:00",
      "end": "2026-11-01T11:32:00+05:00",
      "cycles": 60,
      "avg_duration_s": 40.0,
      "lost_s": 600.0
    },
    {
      "from_cycle": 439,
      "to_cycle": 498,
      "start": "2026-11-01T12:59:00+05:00",
      "end": "2026-11-01T13:39:00+05:00",
      "cycles": 60,
      "avg_duration_s": 40.0,
      "lost_s": 600.0
    },
    {
      "from_cycle": 619,
      "to_cycle": 678,
      "start": "2026-11-01T14:59:00+05:00",
      "end": "2026-11-01T15:39:00+05:00",
      "cycles": 60,
      "avg_duration_s": 40.0,
      "lost_s": 600.0
    }
  ],
  "items": [  // фрагмент: 2 из 240
    {
      "cycle_no": 88,
      "end": "2026-11-01T08:44:10+05:00",
      "duration_s": 40.0,
      "excess_s": 10.0
    },
    {
      "cycle_no": 89,
      "end": "2026-11-01T08:44:50+05:00",
      "duration_s": 40.0,
      "excess_s": 10.0
    }
  ]
}
```
