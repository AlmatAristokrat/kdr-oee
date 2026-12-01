"""Шина событий: `NullBus` в процессе (по умолчанию) или RabbitMQ.

Зачем шина. Живой режим принимает поток событий от шлюза сбора данных. Пока приём, запись и
рассылка живут в одном процессе, подписчики WebSocket привязаны к этому процессу: с `--workers 2`
половина клиентов не увидит половину событий. RabbitMQ разводит три роли:

    эмулятор/шлюз → exchange oee.events (topic)    → очередь oee.ingest  → app.worker: запись
    app.worker    → exchange oee.stream (fanout)   → по очереди на каждый процесс API → WebSocket
    app.worker    → exchange oee.classify (topic)  → очередь oee.classify → app.worker: ИИ

Запись и классификация — две очереди, а не одна. Классификация остановки — это вызов модели на
3–4 с; на площадке это остановленный горячий путь, пока в той же очереди ждут события цикла.
Разные очереди дают разные каналы и разный prefetch, поэтому медленный ИИ не задерживает запись.

`EVENT_BUS=none` оставляет всё как было: демо не зависит от брокера, и падение RabbitMQ на сцене
ничего не ломает (docs/adr/0004).

Дедупликация не нужна: приём идемпотентен по `(machine_id, shift_id, type, record_id, time)`
(docs/adr/0006), поэтому повторная доставка «как минимум один раз» безопасна.
"""

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import get_settings

log = logging.getLogger(__name__)

EXCHANGE_EVENTS = "oee.events"
EXCHANGE_STREAM = "oee.stream"
QUEUE_INGEST = "oee.ingest"
EXCHANGE_DLX = "oee.dlx"
QUEUE_DLQ = "oee.ingest.dlq"

# Медленный путь: свой обмен и своя очередь, чтобы ИИ не стоял в одной очереди с записью.
# Отдельный обмен, а не oee.events: очередь oee.ingest связана с # и проглотила бы свои же задания.
# Обмен и очередь классификации называются одинаково (`oee.classify`) — как `oee.stream` в шине.
EXCHANGE_CLASSIFY = "oee.classify"
QUEUE_CLASSIFY = "oee.classify"
EXCHANGE_CLASSIFY_DLX = "oee.classify.dlx"
QUEUE_CLASSIFY_DLQ = "oee.classify.dlq"

# По одному сообщению на канал классификации: модель и так отвечает секундами, а параллельные
# вызовы на одном процессе только мешают друг другу и общему пулу потоков.
CLASSIFY_PREFETCH = 1
# Запись: десять событий в работе — поток цикла небольшой, а одно событие ждать незачем.
INGEST_PREFETCH = 10

StreamHandler = Callable[[dict[str, Any]], Awaitable[None]]


def enabled() -> bool:
    return get_settings().event_bus == "rabbitmq"


async def connect():
    """Соединение с брокером. Импорт внутри: пакет нужен только в режиме rabbitmq."""
    import aio_pika

    return await aio_pika.connect_robust(get_settings().rabbitmq_url)


async def declare_events_exchange(channel):
    import aio_pika

    return await channel.declare_exchange(EXCHANGE_EVENTS, aio_pika.ExchangeType.TOPIC, durable=True)


async def declare_stream_exchange(channel):
    import aio_pika

    return await channel.declare_exchange(EXCHANGE_STREAM, aio_pika.ExchangeType.FANOUT, durable=True)


async def declare_classify_exchange(channel):
    import aio_pika

    return await channel.declare_exchange(EXCHANGE_CLASSIFY, aio_pika.ExchangeType.TOPIC, durable=True)


async def publish_event(payload: dict[str, Any]) -> None:
    """Опубликовать событие для воркера. Ключ маршрутизации — `{machine_id}.{type}`."""
    routing_key = f"{payload['machine_id']}.{payload['type']}"
    connection = await connect()
    async with connection:
        channel = await connection.channel()
        exchange = await declare_events_exchange(channel)
        await exchange.publish(_message(payload), routing_key=routing_key, timeout=5)


async def publish_classify(payload: dict[str, Any]) -> None:
    """Поставить смену в очередь классификации. Ключ маршрутизации — `{machine_id}.{shift_id}`."""
    routing_key = f"{payload['machine_id']}.{payload['shift_id']}"
    connection = await connect()
    async with connection:
        channel = await connection.channel()
        exchange = await declare_classify_exchange(channel)
        await exchange.publish(_message(payload), routing_key=routing_key, timeout=5)


async def publish_stream(payload: dict[str, Any]) -> None:
    """Разослать обновление во все процессы API (каждый отдаст его своим подписчикам сокета)."""
    connection = await connect()
    async with connection:
        channel = await connection.channel()
        exchange = await declare_stream_exchange(channel)
        await exchange.publish(_message(payload), routing_key="")


def _message(payload: dict[str, Any]):
    import aio_pika

    return aio_pika.Message(
        body=json.dumps(payload, ensure_ascii=False).encode(),
        content_type="application/json",
        delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
    )


async def relay_stream(handler: StreamHandler) -> None:
    """Подписка процесса API на fanout-поток: очередь своя, живёт столько же, сколько процесс.

    Exclusive-очередь с автоудалением: у каждого воркера uvicorn своя, после остановки она
    исчезает — иначе мёртвые очереди копились бы в брокере.
    """

    connection = await connect()
    async with connection:
        channel = await connection.channel()
        exchange = await declare_stream_exchange(channel)
        queue = await channel.declare_queue(exclusive=True, auto_delete=True)
        await queue.bind(exchange)
        async with queue.iterator() as messages:
            async for message in messages:
                async with message.process(requeue=False):
                    try:
                        await handler(json.loads(message.body))
                    except Exception:
                        log.exception("Не удалось разослать событие подписчикам")


async def declare_ingest_queue(channel):
    """Очередь записи с dead-letter обменом: отбракованные события не теряются.

    `x-single-active-consumer` — вот что держит порядок закрытия интервалов, а не везение: у
    очереди с этим флагом RabbitMQ отдаёт сообщения ровно одному консьюмеру в каждый момент,
    даже если запущено несколько `python -m app.worker`. Без него два процесса возьмут соседние
    события одной смены и применят их в обратном порядке (идемпотентность запрещает дубли, но
    не переупорядочивание). Поддержано с RabbitMQ 3.8 (в compose — 3.13), запасной путь не нужен.

    Аргументы существующей очереди изменить нельзя: если очередь oee.ingest уже создана старым
    воркером, брокер ответит PRECONDITION_FAILED — удалите её (`podman compose down -v`).
    """
    import aio_pika

    dlx = await channel.declare_exchange(EXCHANGE_DLX, aio_pika.ExchangeType.FANOUT, durable=True)
    dlq = await channel.declare_queue(QUEUE_DLQ, durable=True)
    await dlq.bind(dlx)
    queue = await channel.declare_queue(
        QUEUE_INGEST,
        durable=True,
        arguments={"x-dead-letter-exchange": EXCHANGE_DLX, "x-single-active-consumer": True},
    )
    await queue.bind(await declare_events_exchange(channel), routing_key="#")
    return queue


async def declare_classify_queue(channel):
    """Очередь классификации: свой DLQ, чтобы ядовитое сообщение не останавливало ИИ.

    Порядок здесь не нужен (классификация идемпотентна по input_hash, docs/adr/0003), поэтому
    `x-single-active-consumer` не ставим: пусть несколько воркеров разбирают задания параллельно.
    """
    import aio_pika

    dlx = await channel.declare_exchange(EXCHANGE_CLASSIFY_DLX, aio_pika.ExchangeType.FANOUT, durable=True)
    dlq = await channel.declare_queue(QUEUE_CLASSIFY_DLQ, durable=True)
    await dlq.bind(dlx)
    queue = await channel.declare_queue(
        QUEUE_CLASSIFY,
        durable=True,
        arguments={"x-dead-letter-exchange": EXCHANGE_CLASSIFY_DLX},
    )
    await queue.bind(await declare_classify_exchange(channel), routing_key="#")
    return queue
