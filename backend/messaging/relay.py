import logging
import os
from datetime import UTC, datetime, timedelta
from time import monotonic, sleep

from pika.exceptions import AMQPError
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database import get_session_factory

from .outbox import OutboxEvent
from .rabbitmq import (
    DISCOVERY_EXCHANGE, HOMEPAGE_QUEUE, PRODUCT_PAGE_QUEUE, SEARCH_QUEUE, ConfirmedPublisher, EventEnvelope,
    RejectedPublish, UnroutablePublish, connect, declare_topology,
)

logger = logging.getLogger(__name__)


def relay_once(sessions: sessionmaker[Session], publisher: ConfirmedPublisher, limit: int = 32) -> int:
    with sessions() as session:
        pending = session.scalars(select(OutboxEvent).where(
            OutboxEvent.published_at.is_(None), OutboxEvent.next_publish_at <= func.now(),
        ).order_by(OutboxEvent.next_publish_at, OutboxEvent.occurred_at, OutboxEvent.event_id).limit(limit)).all()

    published = 0
    for row in pending:
        try:
            event = EventEnvelope.model_validate(row)
            publisher.publish(DISCOVERY_EXCHANGE, event.routing_key, event.model_dump_json().encode(), str(event.event_id))
        except (UnroutablePublish, RejectedPublish, ValidationError) as exc:
            attempts = row.publish_attempts
            delay = min(60, 2 ** min(attempts, 6))
            values = {
                "publish_attempts": attempts + 1,
                "next_publish_at": datetime.now(UTC) + timedelta(seconds=delay),
            }
            logger.warning("outbox_publish_failed event_id=%s error=%s retry_seconds=%d",
                           row.event_id, type(exc).__name__, delay)
        else:
            values = {"published_at": func.now()}
            published += 1
        with sessions.begin() as session:
            session.execute(update(OutboxEvent).where(
                OutboxEvent.event_id == row.event_id, OutboxEvent.published_at.is_(None),
            ).values(**values))
    return published


def report_backlog(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        count, oldest = session.execute(
            select(func.count(), func.min(OutboxEvent.occurred_at)).where(OutboxEvent.published_at.is_(None))
        ).one()
    age = max(0, (datetime.now(UTC) - oldest).total_seconds()) if oldest else 0
    logger.info("outbox_backlog pending=%d oldest_seconds=%.1f", count, age)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("pika").setLevel(logging.WARNING)
    if not (database_url := os.environ.get("DATABASE_URL")):
        logger.error("Set DATABASE_URL before starting the outbox relay.")
        return 1

    sessions = get_session_factory(database_url)
    try:
        next_report = 0.0
        while True:
            try:
                with connect() as connection:
                    channel = connection.channel()
                    declare_topology(channel, (SEARCH_QUEUE, HOMEPAGE_QUEUE, PRODUCT_PAGE_QUEUE))
                    publisher = ConfirmedPublisher(channel)
                    while True:
                        if monotonic() >= next_report:
                            report_backlog(sessions)
                            next_report = monotonic() + 15
                        count = relay_once(sessions, publisher)
                        sleep(0.05 if count == 32 else 0.5)
            except (AMQPError, OSError, SQLAlchemyError) as exc:
                logger.warning("outbox_relay_retry error=%s", type(exc).__name__)
                if monotonic() >= next_report:
                    next_report = monotonic() + 15
                    try:
                        report_backlog(sessions)
                    except SQLAlchemyError:
                        logger.warning("outbox_backlog_unavailable")
                sleep(2)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
