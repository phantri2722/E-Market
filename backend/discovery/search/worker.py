import logging
import os
from threading import Event, Thread
from time import monotonic, sleep

from pika.adapters.thread_safe_connection import Channel
from pika.exceptions import AMQPError
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database import get_session_factory
from backend.messaging.consumer import ATTEMPT_HEADER, consume_delivery
from backend.messaging.rabbitmq import (
    SEARCH_DEAD_LETTER_QUEUE, SEARCH_QUEUE, ConfirmedPublisher, RejectedPublish,
    UnroutablePublish, connect, declare_topology,
)

from .backfill import pending_embeddings, store_embeddings
from .embeddings import MiniLMEncoder
from .events import apply_search_event
from .models import SearchIndexState
from .phrase_embeddings import pending_category_phrases, store_category_phrases

logger = logging.getLogger(__name__)


def consume_once(sessions: sessionmaker[Session], channel: Channel, publisher: ConfirmedPublisher) -> bool:
    return consume_delivery(sessions, channel, publisher, queue=SEARCH_QUEUE,
                            dead_letter_queue=SEARCH_DEAD_LETTER_QUEUE, apply_event=apply_search_event, wait=sleep)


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
                phrases = pending_category_phrases(sessions)
                if pending or phrases:
                    if encoder is None:
                        encoder = MiniLMEncoder()
                        logger.info("search_embedding_model_ready")
                    if phrases:
                        store_category_phrases(sessions, encoder, phrases)
                        logger.info("search_category_embeddings_prepared count=%d", len(phrases))
                    if pending:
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
