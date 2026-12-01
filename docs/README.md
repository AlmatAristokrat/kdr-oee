# Документация

| Документ | Для кого | О чём |
|---|---|---|
| [FEATURES.md](FEATURES.md) | первый взгляд | что умеет система, где это увидеть и как проверить |
| [DEMO.md](DEMO.md) | показ | сценарий на 5 минут по шагам |
| [INTEGRATION.md](INTEGRATION.md) | ИТ заказчика | станок → шлюз → OEE → 1С: что есть и что запланировано |
| [PILOT.md](PILOT.md) | заказчик | этапы внедрения, роли, критерии перехода, риски |
| [ARCHITECTURE.md](ARCHITECTURE.md) | разработчик | слои, модель данных, рост нагрузки |
| [API.md](../API.md) | разработчик | контракт HTTP и WebSocket (интерактивно — `/docs` у запущенного API) |

## Принятые решения (ADR)

| № | Решение |
|---|---|
| [0001](adr/0001-sqlite-to-postgres.md) | одна СУБД — PostgreSQL |
| [0002](adr/0002-no-signal.md) | время без связи вычитается из планового |
| [0003](adr/0003-classification-cache.md) | кеш классификаций адресуется содержимым |
| [0004](adr/0004-event-bus.md) | обработка событий в процессе или через RabbitMQ |
| [0005](adr/0005-ai-ports.md) | цепочка фолбэка вокруг ИИ |
| [0006](adr/0006-idempotent-ingest.md) | приём событий идемпотентен |
| [0007](adr/0007-sync-sqlalchemy.md) | синхронный SQLAlchemy |
| [0008](adr/0008-ingest-and-classify-queues.md) | запись и классификация — разные очереди |
| [0009](adr/0009-human-input-not-telemetry.md) | ввод человека переживает переигровку смены |
| [0010](adr/0010-rabbitmq-event-bus.md) | почему RabbitMQ |
| [0011](adr/0011-erp-export-outbox-pull.md) | выгрузка в 1С: outbox и pull |
