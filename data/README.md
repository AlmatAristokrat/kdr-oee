# Данные

Папка не попадает в git (кроме этого файла). Распакуйте сюда архив участника, чтобы получилась структура:

```
data/
├── basic/S01/{shifts,planned_breaks,states,messages,notes,quality,cycles}.csv
└── advanced/{shifts,planned_breaks,states,messages,notes,quality,cycles}.csv
```

Формат: CSV, UTF-8 с BOM, разделитель — запятая, время ISO 8601 с явным смещением (`+05:00`).

Загрузка в БД:

```bash
cd backend
python -m app.importer data/basic/S01
python -m app.importer data/advanced
```

или через API: `POST /api/import` с телом `{"path": "data/basic/S01"}` (см. API.md).
