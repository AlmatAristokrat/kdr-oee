"""Воркер шины: `python -m app.worker`.

Две независимые корутины на своих соединениях и каналах — быстрый путь и медленный:

    oee.ingest   → применить событие, разослать снимок в oee.stream, при изменении доказательств
                   поставить смену в oee.classify (prefetch 10);
    oee.classify → вызвать классификацию остановок (LLM, 3–4 с на остановку, prefetch 1).

Пока классификация жила в приёмной очереди, одно событие ждало ответа модели: на площадке это
остановленный горячий путь — циклы копились, пока ИИ думал. Теперь медленный ИИ не задерживает
запись, даже если запущен один процесс.

Порядок записи держит брокер: очередь oee.ingest объявлена с `x-single-active-consumer`, поэтому
при нескольких процессах сообщения получает ровно один консьюмер (см. app/bus.py).

Ошибка обработки: сообщение уходит в свой DLQ (oee.ingest.dlq / oee.classify.dlq) — не теряется и
не блокирует очередь. Повторная доставка безопасна: приём идемпотентен (docs/adr/0006).
"""

import asyncio
import json
import logging
from typing import Any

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

    Классификация здесь больше не вызывается: она едет отдельной очередью (`bus.publish_classify`).
    `changed` — единственный признак того, что доказательства для вердикта ИИ изменились.
    """
    event = EventIn.model_validate(payload)
    with SessionLocal() as session:
        changed = apply_event(session, event)
        shift = get_shift(session, event.shift_id, event.machine_id)
        live = LiveMetrics.model_validate(live_metrics(session, shift, latest_time(session, shift)))
    return {"changed": changed, "live": live.model_dump(mode="json")}


def classify_threadsafe(payload: dict[str, Any]) -> None:
    """Классифицировать остановки смены в отдельном потоке: своя сессия, свои транзакции.

    Смена читается заново: между записью события и вызовом модели могли прийти заметка мастера
    или сообщение контроллера — классификация должна видеть свежий контекст, а не снимок события.
    """
    with SessionLocal() as session:
        shift = get_shift(session, payload["shift_id"], payload["machine_id"])
        classify_shifts(session, [shift])


async def handle(message_body: bytes) -> None:
    """Быстрый путь: записать событие, разослать снимок и, если надо, заказать классификацию."""
    payload = json.loads(message_body)
    result = await run_in_threadpool(apply_threadsafe, payload)
    # Рассылаем даже при changed=false: остальные процессы должны обновить индикатор связи
    await bus.publish_stream({"type": "event", "event": payload, "live": result["live"]})
    if result["changed"]:
        await bus.publish_classify(payload)


async def handle_classify(message_body: bytes) -> None:
    """Медленный путь: только ИИ, без записи фактов и без рассылки."""
    await run_in_threadpool(classify_threadsafe, json.loads(message_body))


async def _drain(queue, handler) -> None:
    """Читать очередь до остановки: отказ уходит в DLQ очереди, консьюмер продолжает работу."""
    async with queue.iterator() as messages:
        async for message in messages:
            try:
                await handler(message.body)
            except Exception:
                log.exception("Сообщение отклонено, отправляю в DLQ (%s)", queue.name)
                await message.nack(requeue=False)
            else:
                await message.ack()


async def consume_ingest() -> None:
    """Быстрый консьюмер: пишет события. Своё соединение — свой канал и свой prefetch."""
    connection = await bus.connect()
    async with connection:
        channel = await connection.channel()
        await channel.set_qos(prefetch_count=bus.INGEST_PREFETCH)
        await _drain(await bus.declare_ingest_queue(channel), handle)


async def consume_classify() -> None:
    """Медленный консьюмер: ИИ. Отдельный канал, поэтому 3–4 с модели не держат запись."""
    connection = await bus.connect()
    async with connection:
        channel = await connection.channel()
        await channel.set_qos(prefetch_count=bus.CLASSIFY_PREFETCH)
        await _drain(await bus.declare_classify_queue(channel), handle_classify)


async def consume() -> None:
    settings = get_settings()
    log.info("Воркер шины: %s", settings.rabbitmq_url)
    # Две корутины в одном процессе, но на разных каналах: asyncio переключается на await,
    # поэтому ожидание ответа модели не останавливает запись следующего события.
    await asyncio.gather(consume_ingest(), consume_classify())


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
