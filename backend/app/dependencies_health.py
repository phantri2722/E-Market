"""Probes for the services the API depends on, used by the admin system status.

Readiness (``/api/v1/health/ready``) deliberately checks only PostgreSQL: checkout, cart, and orders keep
working while RabbitMQ or the search service is down (events wait in the outbox, search answers 503).
Taking the API out of a load balancer for those would turn a partial outage into a full one.
These probes report the degraded parts instead, so an operator can see and alert on them.
"""

import os
from dataclasses import dataclass
from typing import Literal

import httpx
import pika

from backend.messaging.rabbitmq import (
    HOMEPAGE_DEAD_LETTER_QUEUE, HOMEPAGE_QUEUE, PRODUCT_PAGE_DEAD_LETTER_QUEUE, PRODUCT_PAGE_QUEUE,
    SEARCH_DEAD_LETTER_QUEUE, SEARCH_QUEUE,
)

Health = Literal["ok", "degraded", "down"]
QUEUES = (
    (SEARCH_QUEUE, False), (SEARCH_DEAD_LETTER_QUEUE, True),
    (HOMEPAGE_QUEUE, False), (HOMEPAGE_DEAD_LETTER_QUEUE, True),
    (PRODUCT_PAGE_QUEUE, False), (PRODUCT_PAGE_DEAD_LETTER_QUEUE, True),
)


@dataclass(frozen=True)
class Probe:
    name: str
    status: Health
    detail: str


@dataclass(frozen=True)
class QueueDepth:
    name: str
    messages: int
    dead_letter: bool


def probe_search_service(timeout: float = 1.0) -> Probe:
    url = os.environ.get("SEARCH_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
    try:
        response = httpx.get(f"{url}/internal/v1/health", timeout=timeout, trust_env=False)
    except httpx.HTTPError as exc:
        return Probe("search-service", "down", f"unreachable ({type(exc).__name__})")
    if response.status_code != 200:
        return Probe("search-service", "down", f"health returned {response.status_code}")
    return Probe("search-service", "ok", "health returned 200")


def probe_broker(timeout: float = 1.5) -> tuple[Probe, list[QueueDepth]]:
    """Connect to RabbitMQ and read queue depths with passive declares (nothing is created)."""
    params = pika.URLParameters(os.environ.get("AMQP_URL", "amqp://emarket:emarket_dev@127.0.0.1:5672/%2F"))
    params.connection_attempts = 1
    params.socket_timeout = timeout
    params.stack_timeout = timeout + 1
    params.blocked_connection_timeout = timeout
    try:
        connection = pika.Connection(params, timeout=timeout + 1)
    except Exception as exc:  # pika raises many types; any of them means "cannot reach the broker"
        return Probe("rabbitmq", "down", f"unreachable ({type(exc).__name__})"), []
    depths: list[QueueDepth] = []
    missing: list[str] = []
    try:
        for name, dead_letter in QUEUES:
            channel = connection.channel()
            try:
                declared = channel.queue_declare(queue=name, passive=True)
                depths.append(QueueDepth(name, declared.method.message_count, dead_letter))
            except pika.exceptions.ChannelClosedByBroker:
                missing.append(name)  # A worker that never started has not declared its queues yet.
    finally:
        try:
            connection.close()
        except Exception:
            pass
    if missing:
        return Probe("rabbitmq", "degraded", f"queues not declared yet: {', '.join(missing)}"), depths
    return Probe("rabbitmq", "ok", f"{len(depths)} queues reachable"), depths
