"""Воркер шины: `python -m app.worker`.

Читает `oee.ingest`, применяет событие к БД и рассылает результат в `oee.stream`, откуда его
забирают процессы API и отдают своим подписчикам WebSocket. Работает только при `EVENT_BUS=rabbitmq`.

Ошибка обработки: сообщение уходит в DLQ (`oee.ingest.dlq`) — не теряется и не блокирует очередь.
Повторная доставка безопасна: приём идемпотентен (docs/adr/0006).
"""

import asyncio
import logging

from fastapi.concurrency import run_in_threadpool

from app import bus
from app.config import get_settings
from app.db import SessionLocal
from app.events import EventIn, apply_event, latest_time, live_metrics
from app.queries import get_shift
from app.schemas import LiveMetrics
from app.stop_service import classify_shifts

log = logging.getLogger(__name__)


def apply_threadsafe(payload: dict) -> dict:
    """Применить событие в отдельном потоке и вернуть живые показатели для рассылки.

    Классификация остановок — часть записи, значит её место в воркере, а не в API: в режиме
    брокера API только публикует. Иначе после живого прогона карточки остановок остались бы
    без вердикта ИИ.
    """
    event = EventIn.model_validate(payload)
    with SessionLocal() as session:
        changed = apply_event(session, event)
        shift = get_shift(session, event.shift_id, event.machine_id)
        live = LiveMetrics.model_validate(live_metrics(session, shift, latest_time(session, shift)))
        if changed:
            classify_shifts(session, [shift])
    return {"changed": changed, "live": live.model_dump(mode="json")}


async def handle(message_body: bytes) -> None:
    import json

    payload = json.loads(message_body)
    result = await run_in_threadpool(apply_threadsafe, payload)
    # Рассылаем даже при changed=false: остальные процессы должны обновить индикатор связи
    await bus.publish_stream({"type": "event", "event": payload, "live": result["live"]})


async def consume() -> None:

    settings = get_settings()
    log.info("Воркер шины: %s", settings.rabbitmq_url)
    connection = await bus.connect()
    async with connection:
        channel = await connection.channel()
        # По одному событию за раз: порядок важнее пропускной способности, поток небольшой
        await channel.set_qos(prefetch_count=1)
        queue = await bus.declare_ingest_queue(channel)
        async with queue.iterator() as messages:
            async for message in messages:
                try:
                    await handle(message.body)
                except Exception:
                    log.exception("Событие отклонено, отправляю в DLQ")
                    await message.nack(requeue=False)
                else:
                    await message.ack()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    if not bus.enabled():
        log.error("EVENT_BUS=%s: воркер нужен только при EVENT_BUS=rabbitmq", get_settings().event_bus)
        return 2
    try:
        asyncio.run(consume())
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
