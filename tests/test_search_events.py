import os
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import unquote, urlsplit
from uuid import uuid4

import numpy as np
import pytest
from pika.exceptions import AMQPConnectionError
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.commerce.catalog.models import Category, Product, Shop
from backend.commerce.catalog.queries import SearchFilters, search_candidate_ids
from backend.discovery.search import worker
from backend.discovery.search.backfill import pending_embeddings, store_embeddings
from backend.discovery.search.embeddings import DIMENSIONS, MODEL_VERSION
from backend.discovery.search.index import SearchIndex, rebuild_search_index
from backend.discovery.search.models import DailySearchPhraseCount, ProcessedEvent, ProductTextEmbedding, SearchDocument, SearchSubmission
from backend.discovery.search.schemas import SearchSubmissionInput
from backend.discovery.search.submissions import record_submission
from backend.discovery.search.worker import ATTEMPT_HEADER, consume_once
from backend.messaging.outbox import OutboxEvent, append_event
from backend.messaging.rabbitmq import (
    DISCOVERY_EXCHANGE, SEARCH_DEAD_LETTER_QUEUE, SEARCH_QUEUE, ConfirmedPublisher, EventEnvelope,
    connect, declare_topology,
)
from backend.messaging.relay import relay_once

MIGRATIONS = Path(__file__).resolve().parents[1] / "database" / "migrations"


@pytest.fixture
def event_sessions():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set TEST_DATABASE_URL to run search event tests.")
    url = make_url(url)
    if not url.database or not url.database.endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must point to a separate database ending in _test.")

    schema = "search_events_" + uuid4().hex
    engine = create_engine(url, hide_parameters=True)
    scoped = create_engine(url, hide_parameters=True, connect_args={"options": f"-c search_path={schema}"})
    with engine.begin() as connection:
        connection.execute(CreateSchema(schema))
    try:
        with scoped.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
            driver = connection.connection.driver_connection
            for migration in sorted(MIGRATIONS.glob("*.sql")):
                driver.execute(migration.read_text(encoding="utf-8"), prepare=False)
        yield sessionmaker(scoped)
    finally:
        scoped.dispose()
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        engine.dispose()


@pytest.fixture
def broker():
    url = os.environ.get("TEST_AMQP_URL")
    if not url:
        pytest.skip("Set TEST_AMQP_URL to an isolated RabbitMQ virtual host ending in _test.")
    test_vhost = unquote(urlsplit(url).path).lstrip("/")
    app_vhost = unquote(urlsplit(os.environ.get("AMQP_URL", "amqp://127.0.0.1/%2F")).path).lstrip("/")
    if not test_vhost.endswith("_test") or test_vhost == app_vhost:
        pytest.fail("TEST_AMQP_URL must point to a separate RabbitMQ virtual host ending in _test.")
    with connect(url) as connection:
        channel = connection.channel()
        declare_topology(channel)
        for queue in (SEARCH_QUEUE, SEARCH_DEAD_LETTER_QUEUE):
            channel.queue_purge(queue)
        yield channel, ConfirmedPublisher(channel)


def enqueue(session, routing_key, **payload):
    append_event(session, routing_key, payload)
    session.flush()


def drain(sessions, broker):
    while consume_once(sessions, *broker):
        pass


def test_catalog_events_reconcile_after_broker_recovery_and_ignore_old_versions(event_sessions, broker):
    sessions = event_sessions
    _, publisher = broker
    with sessions.begin() as session:
        root = Category(name="Outdoors", slug="outdoors")
        tents = Category(name="Tents", slug="tents", parent=root)
        clearance = Category(name="Clearance", slug="clearance")
        product = Product(
            name="Original shelter", description="A lightweight shelter", category=tents,
            shop=Shop(slug="outfitters", name="Outfitters", province_code="01"), unit_price=100, status="active",
        )
        session.add_all([product, clearance])
        session.flush()
        product_id, category_id, clearance_id = product.id, tents.id, clearance.id
        rebuild_search_index(session)
    index = SearchIndex()
    with sessions() as session:
        assert index.get(session).rank("original", {product_id}) == [product_id]
        assert search_candidate_ids(session, SearchFilters(category="outdoors")) == [product_id]
    initial_pending = pending_embeddings(sessions)

    # Simulate a relay that cannot reach RabbitMQ before the catalog edit commits.
    with pytest.raises(AMQPConnectionError):
        connect("amqp://127.0.0.1:1/%2F")
    started = monotonic()
    with sessions.begin() as session:
        product = session.get(Product, product_id)
        product.name, product.brand, product.version = "Aurora shelter", "Trailcraft", 2
        category = session.get(Category, category_id)
        category.name, category.parent_id, category.version = "Camping tents", clearance_id, 3
        enqueue(session, "listing.updated", product_id=product_id, source_version=2)
        enqueue(session, "category.moved", category_id=category_id, source_version=3)
        enqueue(session, "category.renamed", category_id=category_id, source_version=2)
        with sessions() as relay_session:
            assert relay_session.scalar(select(func.count()).select_from(OutboxEvent)) == 0
    with sessions() as session:
        assert session.get(Product, product_id).name == "Aurora shelter"
        assert session.get(SearchDocument, product_id).title == "Original shelter"
        assert session.scalar(select(func.count()).select_from(OutboxEvent).where(OutboxEvent.published_at.is_(None))) == 3

    assert relay_once(sessions, publisher) == 3
    drain(sessions, broker)
    deadline = monotonic() + 5
    while monotonic() < deadline:
        with sessions() as session:
            if index.get(session).rank("aurora", {product_id}) == [product_id]:
                break
        sleep(0.05)
    else:
        pytest.fail("The cached search snapshot did not refresh")
    print(f"Committed edit became searchable after {monotonic() - started:.2f}s")

    class FakeEncoder:
        def encode(self, texts):
            return np.tile(np.eye(1, DIMENSIONS, dtype=np.float32), (len(texts), 1))

    assert store_embeddings(sessions, FakeEncoder(), initial_pending) == 0
    assert store_embeddings(sessions, FakeEncoder(), pending_embeddings(sessions)) == 1
    with sessions() as session:
        document = session.get(SearchDocument, product_id)
        assert (document.title, document.brand, document.category_name) == ("Aurora shelter", "Trailcraft", "Camping tents")
        assert search_candidate_ids(session, SearchFilters(category="outdoors")) == []
        assert search_candidate_ids(session, SearchFilters(category="clearance")) == [product_id]
        stored_hash = session.get(ProductTextEmbedding, (product_id, MODEL_VERSION)).input_hash

    with sessions.begin() as session:
        category = session.get(Category, category_id)
        category.parent_id, category.version = None, 4
        enqueue(session, "category.moved", category_id=category_id, source_version=4)
    assert relay_once(sessions, publisher) == 1
    drain(sessions, broker)
    assert pending_embeddings(sessions) == []

    with sessions.begin() as session:
        product = session.get(Product, product_id)
        product.status, product.version = "withdrawn", 3
        enqueue(session, "listing.withdrawn", product_id=product_id, source_version=3)
    assert relay_once(sessions, publisher) == 1
    drain(sessions, broker)
    with sessions.begin() as session:
        enqueue(session, "listing.created", product_id=product_id, source_version=1)
        enqueue(session, "category.renamed", category_id=category_id, source_version=2)
    assert relay_once(sessions, publisher) == 2
    drain(sessions, broker)
    with sessions.begin() as session:
        document = session.get(SearchDocument, product_id)
        assert (document.active, document.product_version, document.category_version) == (False, 3, 4)
        assert session.get(ProductTextEmbedding, (product_id, MODEL_VERSION)).input_hash == stored_hash
        rebuild_search_index(session)
    with sessions() as session:
        assert session.get(SearchDocument, product_id).active is False
        rebuilt = SearchIndex().get(session)
        assert rebuilt.rank("aurora", {product_id}) == []
        assert rebuilt.semantic_ids == ()


def test_unroutable_submissions_recover_and_redelivery_does_not_duplicate_utc_counts(event_sessions, broker):
    sessions = event_sessions
    channel, publisher = broker
    submission_id = uuid4()
    with sessions.begin() as session:
        assert record_submission(session, SearchSubmissionInput(submission_id=submission_id, query="test phrase"))
        submission = session.get(SearchSubmission, submission_id)
        submission.occurred_at = datetime(2026, 12, 8, 1, tzinfo=UTC) - timedelta(hours=7)
        phrase_id = submission.phrase_id

    channel.queue_unbind(queue=SEARCH_QUEUE, exchange=DISCOVERY_EXCHANGE, routing_key="search.submitted")
    assert relay_once(sessions, publisher) == 0
    with sessions.begin() as session:
        pending = session.scalar(select(OutboxEvent))
        assert pending.published_at is None
        assert pending.publish_attempts == 1
        envelope = EventEnvelope.model_validate(pending)
        pending.next_publish_at = datetime.now(UTC) - timedelta(seconds=1)
    declare_topology(channel)
    with sessions.begin() as session:
        invalid_id = uuid4()
        # Simulate a malformed row already present in the outbox before producer validation.
        session.add(OutboxEvent(
            event_id=invalid_id, routing_key="search.submitted", schema_version=0, payload={},
            next_publish_at=datetime.now(UTC) - timedelta(seconds=10),
        ))
    assert relay_once(sessions, publisher) == 1
    drain(sessions, broker)
    publisher.publish(DISCOVERY_EXCHANGE, envelope.routing_key, envelope.model_dump_json().encode(), str(envelope.event_id))
    drain(sessions, broker)
    with sessions() as session:
        assert session.get(OutboxEvent, envelope.event_id).published_at is not None
        assert session.get(OutboxEvent, invalid_id).published_at is None
        assert session.get(OutboxEvent, invalid_id).publish_attempts == 1
        assert session.get(ProcessedEvent, (SEARCH_QUEUE, envelope.event_id)) is not None
        counts = session.scalars(select(DailySearchPhraseCount)).all()
        assert [(row.phrase_id, row.utc_day, row.submissions) for row in counts] == [(phrase_id, date(2026, 12, 7), 1)]


def test_poison_event_keeps_id_and_is_dead_lettered_after_five_attempts(event_sessions, broker, monkeypatch):
    sessions = event_sessions
    channel, publisher = broker
    event = EventEnvelope(
        event_id=uuid4(), routing_key="search.submitted", schema_version=1,
        payload={"submission_id": str(uuid4())}, occurred_at=datetime.now(UTC),
    )
    delays = []
    monkeypatch.setattr(worker, "sleep", delays.append)
    publisher.publish(DISCOVERY_EXCHANGE, event.routing_key, event.model_dump_json().encode(), str(event.event_id))
    drain(sessions, broker)

    delivery, properties, body = channel.basic_get(queue=SEARCH_DEAD_LETTER_QUEUE)
    assert delivery is not None
    assert properties.headers[ATTEMPT_HEADER] == 5
    assert properties.message_id == str(event.event_id)
    assert EventEnvelope.model_validate_json(body) == event
    assert delays == [1, 2, 4, 8]
    channel.basic_ack(delivery.delivery_tag)
    with sessions() as session:
        assert session.get(ProcessedEvent, (SEARCH_QUEUE, event.event_id)) is None
        assert session.scalar(select(func.count()).select_from(DailySearchPhraseCount)) == 0


def test_publisher_deadline_abandons_uncertain_confirm():
    class SilentChannel:
        def add_on_return_callback(self, callback):
            pass

        def confirm_delivery(self, callback, *, timeout):
            pass

        def basic_publish(self, **options):
            assert options["mandatory"]

    publisher = ConfirmedPublisher(SilentChannel(), timeout=0.01)
    with pytest.raises(TimeoutError, match="confirmation timed out"):
        publisher.publish(DISCOVERY_EXCHANGE, "search.submitted", b"{}", None)
    with pytest.raises(TimeoutError, match="Reconnect"):
        publisher.publish(DISCOVERY_EXCHANGE, "search.submitted", b"{}", None)
