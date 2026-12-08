import logging
import os
from threading import Event, Thread
from time import monotonic, sleep

from pika.adapters.thread_safe_connection import Channel
from pika.exceptions import AMQPError
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database import get_session_factory
from backend.messaging.consumer import consume_delivery
from backend.messaging.rabbitmq import (
    HOMEPAGE_DEAD_LETTER_QUEUE, HOMEPAGE_QUEUE, ConfirmedPublisher, RejectedPublish, UnroutablePublish,
    connect, declare_topology,
)

from .events import apply_homepage_event
from .profile_worker import maintain_profiles
from .ranking import maintain_rankings

logger = logging.getLogger(__name__)


def consume_once(sessions: sessionmaker[Session], channel: Channel, publisher: ConfirmedPublisher) -> bool:
    return consume_delivery(sessions, channel, publisher, queue=HOMEPAGE_QUEUE,
                            dead_letter_queue=HOMEPAGE_DEAD_LETTER_QUEUE, apply_event=apply_homepage_event, wait=sleep)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("pika").setLevel(logging.WARNING)
    if not (database_url := os.environ.get("DATABASE_URL")):
        logger.error("Set DATABASE_URL before starting the homepage worker.")
        return 1
    sessions = get_session_factory(database_url)
    stop = Event()
    ranking = Thread(target=maintain_rankings, args=(sessions, stop), daemon=True)
    profiles = Thread(target=maintain_profiles, args=(sessions, stop), daemon=True)
    ranking.start()
    profiles.start()
    try:
        next_report = 0.0
        while True:
            try:
                with connect() as connection:
                    channel = connection.channel()
                    declare_topology(channel, (HOMEPAGE_QUEUE,))
                    publisher = ConfirmedPublisher(channel)
                    while True:
                        if monotonic() >= next_report:
                            ready = channel.queue_declare(queue=HOMEPAGE_QUEUE, passive=True).method.message_count
                            dead = channel.queue_declare(queue=HOMEPAGE_DEAD_LETTER_QUEUE, passive=True).method.message_count
                            logger.info("homepage_queue_depth ready=%d dead_lettered=%d", ready, dead)
                            next_report = monotonic() + 15
                        if not consume_once(sessions, channel, publisher):
                            sleep(0.25)
            except (AMQPError, OSError, RejectedPublish, UnroutablePublish) as exc:
                logger.warning("homepage_worker_reconnect error=%s", type(exc).__name__)
                sleep(2)
    except KeyboardInterrupt:
        return 0
    finally:
        stop.set()
        ranking.join(timeout=2)
        profiles.join(timeout=2)


if __name__ == "__main__":
    raise SystemExit(main())
