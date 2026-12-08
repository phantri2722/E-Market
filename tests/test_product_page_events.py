from datetime import UTC, datetime
from time import monotonic
from uuid import uuid4

import pytest
from pika.exceptions import AMQPConnectionError

from backend.commerce.catalog.models import Product, ProductImage
from backend.discovery.search.models import ProcessedEvent
from backend.discovery.similar_products.events import apply_product_page_event
from backend.discovery.similar_products.image_embeddings import IMAGE_DIMENSIONS, IMAGE_MODEL_VERSION
from backend.discovery.similar_products.image_jobs import claim_image_job, finish_image_job
from backend.discovery.similar_products.models import ProductImageEmbedding, ProductImageEmbeddingJob
from backend.messaging.consumer import ATTEMPT_HEADER, consume_delivery
from backend.messaging.outbox import append_event
from backend.messaging.rabbitmq import (
    DISCOVERY_EXCHANGE, PRODUCT_PAGE_DEAD_LETTER_QUEUE, PRODUCT_PAGE_QUEUE, EventEnvelope, connect, declare_topology,
)
from backend.messaging.relay import relay_once

from test_buyer_checkout import checkout_db


def test_product_page_worker_reconciles_latest_image_after_replay_and_withdrawal(checkout_db, broker):
    sessions, (product_id, _) = checkout_db
    product_id = int(product_id)
    channel, publisher = broker
    declare_topology(channel, (PRODUCT_PAGE_QUEUE,))
    channel.queue_purge(PRODUCT_PAGE_QUEUE)
    channel.queue_purge(PRODUCT_PAGE_DEAD_LETTER_QUEUE)

    def consume():
        return consume_delivery(sessions, channel, publisher, queue=PRODUCT_PAGE_QUEUE,
                                dead_letter_queue=PRODUCT_PAGE_DEAD_LETTER_QUEUE,
                                apply_event=apply_product_page_event, wait=lambda _: None)

    with pytest.raises(AMQPConnectionError):
        connect("amqp://127.0.0.1:1/%2F")
    with sessions.begin() as session:
        image = ProductImage(product_id=product_id, position=0, url="https://m.media-amazon.com/old.jpg")
        session.add(image)
        session.flush()
        image_id = image.id
        append_event(session, "listing.created", {"product_id": product_id, "source_version": 1})
    assert relay_once(sessions, publisher) == 1 and consume()
    with sessions.begin() as session:
        old = claim_image_job(session, datetime.now(UTC))
        assert old is not None
        product = session.get(Product, product_id)
        product.version = 2
        session.get(ProductImage, image_id).url = "https://m.media-amazon.com/new.jpg"
        append_event(session, "listing.updated", {"product_id": product_id, "source_version": 2})
        append_event(session, "listing.created", {"product_id": product_id, "source_version": 1})
    committed = monotonic()
    assert relay_once(sessions, publisher) == 2 and consume() and consume()
    with sessions.begin() as session:
        assert not finish_image_job(session, old, datetime.now(UTC), failure="late_result")
        fresh = claim_image_job(session, datetime.now(UTC))
        assert fresh is not None and fresh.url.endswith("/new.jpg")
    with sessions.begin() as session:
        assert finish_image_job(session, fresh, datetime.now(UTC), vector=[1.0] + [0.0] * (IMAGE_DIMENSIONS - 1))
    with sessions() as session:
        assert session.get(ProductImageEmbedding, (image_id, IMAGE_MODEL_VERSION)).input_hash == fresh.input_hash
    print(f"Simulated image inference became visible {monotonic() - committed:.3f}s after the committed image edit.")
    with sessions.begin() as session:
        session.get(Product, product_id).status = "withdrawn"
        session.get(Product, product_id).version = 3
        append_event(session, "listing.withdrawn", {"product_id": product_id, "source_version": 3})
    assert relay_once(sessions, publisher) == 1 and consume()
    older = EventEnvelope(
        event_id=uuid4(), schema_version=1, routing_key="listing.updated", occurred_at=datetime.now(UTC),
        payload={"product_id": product_id, "source_version": 2},
    )
    for _ in range(2):
        publisher.publish(DISCOVERY_EXCHANGE, older.routing_key, older.model_dump_json().encode(), str(older.event_id))
        assert consume()
    with sessions() as session:
        assert session.get(ProductImageEmbeddingJob, (product_id, IMAGE_MODEL_VERSION)) is None
        assert session.get(ProcessedEvent, (PRODUCT_PAGE_QUEUE, older.event_id)) is not None

    poison = older.model_copy(update={"event_id": uuid4(), "payload": {"product_id": "invalid"}})
    publisher.publish(DISCOVERY_EXCHANGE, poison.routing_key, poison.model_dump_json().encode(), str(poison.event_id))
    for _ in range(5):
        assert consume()
    delivery, properties, _ = channel.basic_get(PRODUCT_PAGE_DEAD_LETTER_QUEUE)
    assert delivery is not None and properties.message_id == str(poison.event_id)
    assert properties.headers[ATTEMPT_HEADER] == 5
    channel.basic_ack(delivery.delivery_tag)
    with sessions() as session:
        assert session.get(ProcessedEvent, (PRODUCT_PAGE_QUEUE, poison.event_id)) is None
