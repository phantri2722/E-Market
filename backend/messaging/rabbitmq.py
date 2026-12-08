import os
from threading import Event
from uuid import UUID

import pika
from pika.adapters.thread_safe_connection import Channel
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

DISCOVERY_EXCHANGE = "discovery.events"
SEARCH_QUEUE = "search.events"
SEARCH_DEAD_LETTER_QUEUE = "search.events.dead"
HOMEPAGE_QUEUE = "homepage.events"
HOMEPAGE_DEAD_LETTER_QUEUE = "homepage.events.dead"
PRODUCT_PAGE_QUEUE = "product-page.events"
PRODUCT_PAGE_DEAD_LETTER_QUEUE = "product-page.events.dead"
LISTING_KEYS = ("listing.created", "listing.updated", "listing.withdrawn")
CATEGORY_KEYS = ("category.created", "category.renamed", "category.moved")
CATALOG_KEYS = (*LISTING_KEYS, *CATEGORY_KEYS)
BINDINGS = {
    SEARCH_QUEUE: (*CATALOG_KEYS, "search.submitted"),
    HOMEPAGE_QUEUE: (*CATALOG_KEYS, "product.viewed", "cart.item_added", "order.paid", "order.cancelled", "search.submitted"),
    PRODUCT_PAGE_QUEUE: CATALOG_KEYS,
}


class EventEnvelope(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    event_id: UUID
    routing_key: str = Field(min_length=1)
    schema_version: int = Field(ge=1)
    payload: dict[str, object]
    occurred_at: AwareDatetime


def connect(url: str | None = None) -> pika.Connection:
    params = pika.URLParameters(url or os.environ.get("AMQP_URL", "amqp://emarket:emarket_dev@127.0.0.1:5672/%2F"))
    params.connection_attempts = 1
    params.socket_timeout = 3
    params.stack_timeout = 5
    params.blocked_connection_timeout = 5
    params.heartbeat = 15
    return pika.Connection(params, timeout=5)


def declare_topology(channel: Channel, queues: tuple[str, ...] = (SEARCH_QUEUE,)) -> None:
    channel.exchange_declare(exchange=DISCOVERY_EXCHANGE, exchange_type="topic", durable=True)
    for queue in queues:
        channel.queue_declare(queue=queue, durable=True)
        for key in BINDINGS[queue]:
            channel.queue_bind(queue=queue, exchange=DISCOVERY_EXCHANGE, routing_key=key)
    if SEARCH_QUEUE in queues:
        channel.queue_declare(queue=SEARCH_DEAD_LETTER_QUEUE, durable=True)
    if HOMEPAGE_QUEUE in queues:
        channel.queue_declare(queue=HOMEPAGE_DEAD_LETTER_QUEUE, durable=True)
    if PRODUCT_PAGE_QUEUE in queues:
        channel.queue_declare(queue=PRODUCT_PAGE_DEAD_LETTER_QUEUE, durable=True)


class UnroutablePublish(Exception):
    pass


class RejectedPublish(Exception):
    pass


class ConfirmedPublisher:
    """One publish in flight. Discard the connection after an uncertain confirmation."""

    def __init__(self, channel: Channel, timeout: float = 5) -> None:
        self._channel = channel
        self._timeout = timeout
        self._confirmed = Event()
        self._returned = False
        self._acked = False
        self._expired = False
        channel.add_on_return_callback(self._on_return)
        channel.confirm_delivery(self._on_confirm, timeout=timeout)

    def _on_return(self, _channel, _method, _properties, _body) -> None:
        self._returned = True

    def _on_confirm(self, frame) -> None:
        self._acked = isinstance(frame.method, pika.spec.Basic.Ack)
        self._confirmed.set()

    def publish(
        self, exchange: str, key: str, body: bytes, message_id: str | None,
        *, headers: dict[str, object] | None = None,
    ) -> None:
        if self._expired:
            raise TimeoutError("Reconnect after an uncertain publisher confirmation")
        self._confirmed.clear()
        self._returned = False
        self._channel.basic_publish(
            exchange=exchange,
            routing_key=key,
            body=body,
            mandatory=True,
            properties=pika.BasicProperties(
                content_type="application/json", delivery_mode=pika.DeliveryMode.Persistent,
                message_id=message_id, headers=headers,
            ),
        )
        if not self._confirmed.wait(self._timeout):
            self._expired = True
            raise TimeoutError("RabbitMQ publisher confirmation timed out")
        # RabbitMQ delivers a mandatory return before the confirm on this channel.
        if self._returned:
            raise UnroutablePublish
        if not self._acked:
            raise RejectedPublish
