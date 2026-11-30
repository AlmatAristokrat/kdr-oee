# Данные

## Что здесь есть

- `data/seed/S01/` — **трекается в git**. Эталонная смена из кейса (синтетика): семь CSV-файлов.
  Нужна, чтобы чистый клон сразу показывал OEE 76,00 %. На ней же работает демо и тесты.
- `data/basic/`, `data/advanced/` — **не трекаются**. Сюда распаковывается архив участника:
  `basic/S01` и `advanced` (смены S02–S10).

## Формат

CSV, UTF-8 с BOM, разделитель — запятая, время ISO 8601 с явным смещением (`+05:00`).
Состав набора: `shifts, planned_breaks, states, messages, notes, quality, cycles`.

## Загрузка

Через экран (кнопка «Импорт» — список наборов приходит с сервера, `GET /api/import/sources`)
или из терминала:

```bash
task seed                      # data/seed/S01
cd backend && ../.venv/bin/python -m app.importer data/advanced
```

Или через API: `POST /api/import` с телом `{"path": "data/advanced"}` (см. API.md).

## Чистый стенд

`docker compose down -v` удаляет том с БД; при следующем старте смена загрузится заново,
потому что `AUTO_IMPORT_ON_START=true` в `.env.example`.
