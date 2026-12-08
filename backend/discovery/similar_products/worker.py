import logging
import os
from datetime import UTC, datetime
from threading import Event, Thread
from time import monotonic, sleep

from pika.exceptions import AMQPError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from backend.app.database import get_session_factory
from backend.messaging.consumer import consume_delivery
from backend.messaging.rabbitmq import (
    PRODUCT_PAGE_DEAD_LETTER_QUEUE, PRODUCT_PAGE_QUEUE, ConfirmedPublisher, RejectedPublish,
    UnroutablePublish, connect, declare_topology,
)

from .events import apply_product_page_event
from .image_embeddings import IMAGE_MODEL_VERSION, ClipImageEncoder
from .image_jobs import backfill_image_jobs, claim_image_job, finish_image_job
from .images import ImageDownloadError, ImageFetcher, UnusableImage, decode_image
from .models import ProductImageEmbeddingJob

logger = logging.getLogger(__name__)


def process_image_job(sessions: sessionmaker[Session], fetcher: ImageFetcher, encoder: ClipImageEncoder) -> bool:
    with sessions.begin() as session:
        claim = claim_image_job(session, datetime.now(UTC))
    if claim is None:
        return False

    failure, permanent, vector = None, False, None
    try:
        with decode_image(fetcher.fetch(claim.url)) as image:
            vector = encoder.encode(image)
    except UnusableImage as exc:
        failure, permanent = str(exc), True
    except ImageDownloadError as exc:
        failure = str(exc)
    except Exception:
        logger.warning("image_inference_failed product_id=%d", claim.product_id)
        failure = "image_inference_failed"

    with sessions.begin() as session:
        applied = finish_image_job(session, claim, datetime.now(UTC), vector=vector, failure=failure, permanent=permanent)
    if applied and failure:
        logger.warning("image_job_failed product_id=%d reason=%s", claim.product_id, failure)
    return True


def maintain_image_jobs(sessions: sessionmaker[Session], stop: Event) -> None:
    fetcher = ImageFetcher()
    encoder = None
    scheduled = False
    next_report = 0.0
    while not stop.is_set():
        try:
            if not scheduled:
                count = backfill_image_jobs(sessions)
                logger.info("image_bootstrap_enqueued products=%d", count)
                scheduled = True
            if monotonic() >= next_report:
                job = ProductImageEmbeddingJob
                with sessions() as session:
                    pending, failed = session.execute(select(
                        func.count().filter(job.next_attempt_at.is_not(None)),
                        func.count().filter(job.next_attempt_at.is_(None)),
                    ).where(job.model_version == IMAGE_MODEL_VERSION)).one()
                logger.info("image_jobs pending=%d failed=%d", pending, failed)
                next_report = monotonic() + 15
            if encoder is None:
                encoder = ClipImageEncoder()
                logger.info("image_encoder_ready")
            if not process_image_job(sessions, fetcher, encoder):
                stop.wait(1)
        except Exception as exc:
            logger.warning("image_worker_retry error=%s", type(exc).__name__)
            stop.wait(10)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("pika").setLevel(logging.WARNING)
    if not (database_url := os.environ.get("DATABASE_URL")):
        logger.error("Set DATABASE_URL before starting the product-page worker.")
        return 1
    sessions = get_session_factory(database_url)
    stop = Event()
    images = Thread(target=maintain_image_jobs, args=(sessions, stop), daemon=True)
    try:
        next_report = 0.0
        while True:
            try:
                with connect() as connection:
                    channel = connection.channel()
                    declare_topology(channel, (PRODUCT_PAGE_QUEUE,))
                    if images.ident is None:
                        images.start()
                    publisher = ConfirmedPublisher(channel)
                    while True:
                        if monotonic() >= next_report:
                            ready = channel.queue_declare(queue=PRODUCT_PAGE_QUEUE, passive=True).method.message_count
                            dead = channel.queue_declare(queue=PRODUCT_PAGE_DEAD_LETTER_QUEUE, passive=True).method.message_count
                            logger.info("product_page_queue_depth ready=%d dead_lettered=%d", ready, dead)
                            next_report = monotonic() + 15
                        if not consume_delivery(sessions, channel, publisher, queue=PRODUCT_PAGE_QUEUE,
                                                dead_letter_queue=PRODUCT_PAGE_DEAD_LETTER_QUEUE,
                                                apply_event=apply_product_page_event):
                            sleep(0.25)
            except (AMQPError, OSError, RejectedPublish, UnroutablePublish) as exc:
                logger.warning("product_page_worker_reconnect error=%s", type(exc).__name__)
                sleep(2)
    except KeyboardInterrupt:
        return 0
    finally:
        stop.set()
        if images.ident is not None:
            images.join(timeout=2)


if __name__ == "__main__":
    raise SystemExit(main())
