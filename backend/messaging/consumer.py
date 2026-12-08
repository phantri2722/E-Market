import logging
from collections.abc import Callable
from time import sleep

from pika.adapters.thread_safe_connection import Channel
from sqlalchemy.orm import Session, sessionmaker

from .rabbitmq import ConfirmedPublisher, EventEnvelope

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
ATTEMPT_HEADER = "x-emarket-attempt"


def consume_delivery(
    sessions: sessionmaker[Session], channel: Channel, publisher: ConfirmedPublisher, *,
    queue: str, dead_letter_queue: str, apply_event: Callable[[Session, EventEnvelope], bool],
    wait: Callable[[float], None] = sleep,
) -> bool:
    method, properties, body = channel.basic_get(queue=queue, auto_ack=False)
    if method is None:
        return False

    attempt = (properties.headers or {}).get(ATTEMPT_HEADER, 1)
    if type(attempt) is not int or not 1 <= attempt <= MAX_ATTEMPTS:
        attempt = 1
    event = None
    try:
        event = EventEnvelope.model_validate_json(body)
        with sessions.begin() as session:
            apply_event(session, event)
    except Exception as exc:
        target = dead_letter_queue
        if attempt < MAX_ATTEMPTS:
            wait(2 ** (attempt - 1))
            target = queue
        logger.warning("event_failed queue=%s event_id=%s attempt=%d target=%s error=%s",
                       queue, event.event_id if event else None, attempt, target, type(exc).__name__)
        # An unconfirmed handoff must leave the original unacknowledged.
        publisher.publish("", target, body, properties.message_id,
                          headers={ATTEMPT_HEADER: min(attempt + 1, MAX_ATTEMPTS)})

    channel.basic_ack(delivery_tag=method.delivery_tag)
    return True
