import logging
import os
from threading import Event, Thread
from time import monotonic, sleep

from pika.adapters.thread_safe_connection import Channel
from pika.exceptions import AMQPError
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database import get_session_factory
from backend.messaging.rabbitmq import (
    SEARCH_DEAD_LETTER_QUEUE, SEARCH_QUEUE, ConfirmedPublisher, EventEnvelope, RejectedPublish,
    UnroutablePublish, connect, declare_topology,
)

from .backfill import pending_embeddings, store_embeddings
from .embeddings import MiniLMEncoder
from .events import apply_search_event
from .models import SearchIndexState

logger = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
ATTEMPT_HEADER = "x-emarket-attempt"


def consume_once(sessions: sessionmaker[Session], channel: Channel, publisher: ConfirmedPublisher) -> bool:
    method, properties, body = channel.basic_get(queue=SEARCH_QUEUE, auto_ack=False)
    if method is None:
        return False

    attempt = (properties.headers or {}).get(ATTEMPT_HEADER, 1)
    if type(attempt) is not int or not 1 <= attempt <= MAX_ATTEMPTS:
        attempt = 1
    event = None
    try:
        event = EventEnvelope.model_validate_json(body)
        with sessions.begin() as session:
            apply_search_event(session, event)
    except Exception as exc:
        target = SEARCH_DEAD_LETTER_QUEUE
        if attempt < MAX_ATTEMPTS:
            sleep(2 ** (attempt - 1))
            target = SEARCH_QUEUE
        logger.warning(
            "search_event_failed event_id=%s attempt=%d target=%s error=%s",
            event.event_id if event else None, attempt, target, type(exc).__name__,
        )
        # Default-exchange routing keeps a search retry out of other discovery queues.
        # A failed or uncertain handoff leaves the original unacknowledged.
        publisher.publish("", target, body, properties.message_id,
                          headers={ATTEMPT_HEADER: min(attempt + 1, MAX_ATTEMPTS)})

    channel.basic_ack(delivery_tag=method.delivery_tag)
    return True


def maintain_embeddings(sessions: sessionmaker[Session], stop: Event) -> None:
    encoder = None
    last_generation = None
    while not stop.is_set():
        try:
            with sessions() as session:
                state = session.get(SearchIndexState, 1)
                generation = state.generation if state else None
            if generation is not None and generation != last_generation:
                pending = pending_embeddings(sessions)
                if pending:
                    if encoder is None:
                        encoder = MiniLMEncoder()
                        logger.info("search_embedding_model_ready")
                    written = store_embeddings(sessions, encoder, pending)
                    logger.info("search_embeddings_updated requested=%d written=%d", len(pending), written)
                last_generation = generation
        except Exception as exc:
            logger.warning("search_embedding_retry error=%s", type(exc).__name__)
            stop.wait(5)
        else:
            stop.wait(2)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("pika").setLevel(logging.WARNING)
    if not (database_url := os.environ.get("DATABASE_URL")):
        logger.error("Set DATABASE_URL before starting the search worker.")
        return 1

    sessions = get_session_factory(database_url)
    stop = Event()
    embeddings = Thread(target=maintain_embeddings, args=(sessions, stop), daemon=True)
    embeddings.start()
    try:
        next_report = 0.0
        while True:
            try:
                with connect() as connection:
                    channel = connection.channel()
                    declare_topology(channel)
                    publisher = ConfirmedPublisher(channel)
                    while True:
                        if monotonic() >= next_report:
                            queued = channel.queue_declare(queue=SEARCH_QUEUE, passive=True).method.message_count
                            dead = channel.queue_declare(queue=SEARCH_DEAD_LETTER_QUEUE, passive=True).method.message_count
                            logger.info("search_queue_depth ready=%d dead_lettered=%d", queued, dead)
                            next_report = monotonic() + 15
                        if not consume_once(sessions, channel, publisher):
                            sleep(0.25)
            except (AMQPError, OSError, RejectedPublish, UnroutablePublish) as exc:
                logger.warning("search_worker_reconnect error=%s", type(exc).__name__)
                sleep(2)
    except KeyboardInterrupt:
        return 0
    finally:
        stop.set()
        embeddings.join(timeout=2)


if __name__ == "__main__":
    raise SystemExit(main())
