from datetime import UTC, datetime, timedelta
from uuid import uuid4

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from backend.app.main import app
from backend.commerce.catalog.models import Product
from backend.discovery.homepage import worker as homepage_worker
from backend.discovery.homepage.events import apply_homepage_event
from backend.discovery.homepage.models import ShopperProfile
from backend.discovery.homepage.profile_queries import due_profile_ids, initialize_profiles, load_profile_inputs, publish_profile
from backend.discovery.homepage.profile_worker import rebuild_profile
from backend.discovery.homepage.profiles import Evidence, build_interest_vector
from backend.discovery.homepage.query_embeddings import fetch_query_embedding
from backend.discovery.search.embeddings import DIMENSIONS, MODEL_VERSION, embedding_text, input_hash
from backend.discovery.search.main import app as search_app, query_encoder
from backend.discovery.search.models import DailySearchPhraseCount, ProcessedEvent, ProductTextEmbedding, SearchIndexState, SearchPhraseEmbedding
from backend.discovery.search.worker import consume_once as consume_search
from backend.messaging.outbox import OutboxEvent
from backend.messaging.rabbitmq import HOMEPAGE_DEAD_LETTER_QUEUE, HOMEPAGE_QUEUE, SEARCH_QUEUE, EventEnvelope, declare_topology
from backend.messaging.relay import relay_once

from test_buyer_checkout import checkout_db, pay, register, reviewed_cart


def axis(index):
    return np.eye(1, DIMENSIONS, index).ravel()


def add_product_embedding(session, product_id, vector):
    product = session.get(Product, int(product_id))
    if not product.description:
        product.description = "A product from the test catalog"
    text = embedding_text(product.name, product.category.name, product.brand, product.description)
    session.add(ProductTextEmbedding(product_id=product.id, model_version=MODEL_VERSION,
                                     input_hash=input_hash(text), embedding=vector.tolist()))


def event(key, **payload):
    return EventEnvelope(event_id=uuid4(), routing_key=key, schema_version=1, occurred_at=datetime.now(UTC), payload=payload)


def process(sessions, *events):
    with sessions.begin() as session:
        return [apply_homepage_event(session, item) for item in events]


def test_interest_weights_decay_qualification_and_expiry():
    today = datetime.now(UTC).date()
    old = today - timedelta(days=14)
    edge = today - timedelta(days=59)
    expired = today - timedelta(days=60)
    future = today + timedelta(days=1)
    evidence = Evidence({(1, today), (1, expired), (1, future)}, {(2, old)}, {(11, today): {3, 4, 999}},
                        {(5, today), (5, edge), (5, expired)})
    products = {p: axis(p) for p in range(1, 5)}
    phrases = {5: axis(5)}
    result = build_interest_vector(evidence, products, phrases, today)
    expected = axis(1) + 1.5 * axis(2) + 2.5 * (axis(3) + axis(4)) + 2 * (1 + 0.5 ** (59 / 14)) * axis(5)
    assert np.allclose(result.embedding, expected / np.linalg.norm(expected))
    assert result.valid_until.date() == future
    assert build_interest_vector(Evidence({(1, today), (1, old)}, set(), {}, {(5, today)}), products, phrases, today) is None
    assert build_interest_vector(Evidence(set(), set(), {}, {(5, today)}), products, phrases, today) is None

    cancelled_out = Evidence(set(), {(1, today), (2, old), (3, old)}, {}, set())
    opposed = {1: axis(1), 2: -axis(1), 3: -axis(1)}
    balanced = build_interest_vector(cancelled_out, opposed, {}, today)
    assert balanced.embedding is None
    assert balanced.valid_until.date() == old + timedelta(days=60)
    after_expiry = build_interest_vector(cancelled_out, opposed, {}, balanced.valid_until.date())
    assert after_expiry.embedding == axis(1).tolist()


def test_query_embedding_service_checks_available_encoder(monkeypatch):
    class Encoder:
        def embed(self, text):
            assert text == "winter hat"
            return axis(1)

    monkeypatch.setitem(search_app.dependency_overrides, query_encoder, Encoder)
    with TestClient(search_app) as client:
        route = "/internal/v1/embeddings/query"
        result = client.post(route, json={"text": " winter hat "})
        assert result.status_code == 200
        assert result.json() == {"model_version": MODEL_VERSION, "embedding": axis(1).tolist()}
        assert client.post(route, json={"text": " "}).status_code == 422
        monkeypatch.setitem(search_app.dependency_overrides, query_encoder, lambda: None)
        assert client.post(route, json={"text": "winter hat"}).status_code == 503


@pytest.mark.parametrize("status,version,shape", [(503, MODEL_VERSION, 384), (200, "wrong", 384), (200, MODEL_VERSION, 2)])
def test_query_embedding_client_rejects_bad_responses(status, version, shape):
    transport = httpx.MockTransport(lambda _: httpx.Response(status, json={
        "model_version": version, "embedding": [1] * shape,
    }))
    with httpx.Client(transport=transport) as client:
        assert fetch_query_embedding(client, "hat") is None


def test_search_fanout_deduplicates_and_ignores_guests(checkout_db, broker):
    sessions, _ = checkout_db
    channel, publisher = broker
    declare_topology(channel, (HOMEPAGE_QUEUE,))
    try:
        with TestClient(app) as client:
            buyer, headers = register(client)
            for identity in (headers, {}):
                result = client.post("/api/v1/search-submissions", headers=identity, json={
                    "submission_id": str(uuid4()), "query": "hats",
                })
                assert result.status_code == 204
        assert relay_once(sessions, publisher) == 2
        assert consume_search(sessions, channel, publisher)
        assert consume_search(sessions, channel, publisher)
        assert homepage_worker.consume_once(sessions, channel, publisher)
        assert homepage_worker.consume_once(sessions, channel, publisher)
        with sessions() as session:
            assert session.scalars(select(ShopperProfile.shopper_id)).all() == [buyer]
            assert session.get(ShopperProfile, buyer).requested_revision == 1
            count = session.scalars(select(DailySearchPhraseCount)).one()
            assert count.submissions == 2
            first = session.scalars(select(OutboxEvent)).first()
            message = EventEnvelope.model_validate(first)
            assert session.get(ProcessedEvent, (SEARCH_QUEUE, message.event_id)) is not None
            assert session.get(ProcessedEvent, (HOMEPAGE_QUEUE, message.event_id)) is not None
        assert process(sessions, message) == [False]
    finally:
        channel.queue_delete(HOMEPAGE_QUEUE)
        channel.queue_delete(HOMEPAGE_DEAD_LETTER_QUEUE)


def test_profile_expiry_cancellation_and_stale_revision(checkout_db):
    sessions, (first, second) = checkout_db
    now = datetime.now(UTC)
    with TestClient(app) as client:
        buyer, headers = register(client)
        order = pay(client, headers, reviewed_cart(client, headers, (first,))).json()["orders"][0]["shop_order_id"]
        with sessions.begin() as session:
            add_product_embedding(session, first, axis(1))
        with sessions.begin() as session:
            initialize_profiles(session, now)
            initialize_profiles(session, now)
        paid = event("order.paid", shop_order_id=int(order))
        cancelled = event("order.cancelled", shop_order_id=int(order))
        process(sessions, paid, event("product.viewed", product_id=int(second), shopper_id=buyer))
        with httpx.Client() as offline:
            rebuild_profile(sessions, offline, buyer)
            with sessions() as session:
                stale = load_profile_inputs(session, buyer, now)
                profile = session.get(ShopperProfile, buyer)
                assert profile.interest_embedding == axis(1).tolist()
                assert due_profile_ids(session, profile.valid_until) == [buyer]
            assert client.post(f"/api/v1/orders/{order}/cancel", headers=headers).status_code == 200
            assert process(sessions, cancelled, paid, event("order.paid", shop_order_id=int(order))) == [True, False, True]
            with sessions.begin() as session:
                assert session.get(ShopperProfile, buyer).needs_revalidation
                assert not publish_profile(session, buyer, stale, None, now, False)
            assert client.get("/api/v1/recommended", headers=headers).json()["mode"] == "catalog"
            rebuild_profile(sessions, offline, buyer)
            with sessions() as session:
                profile = session.get(ShopperProfile, buyer)
                assert profile.interest_embedding is None and not profile.needs_revalidation
                before_generation = load_profile_inputs(session, buyer, now)
            with sessions.begin() as session:
                add_product_embedding(session, second, axis(2))
                generation = session.get(SearchIndexState, 1)
                if generation is None:
                    session.add(SearchIndexState(id=1, generation=1))
                else:
                    generation.generation += 1
            with sessions.begin() as session:
                assert due_profile_ids(session, now) == [buyer]
                assert not publish_profile(session, buyer, before_generation, None, now, False)
            process(sessions, event("product.viewed", product_id=int(first), shopper_id=buyer))
            rebuild_profile(sessions, offline, buyer)
            with sessions() as session:
                assert np.allclose(session.get(ShopperProfile, buyer).interest_embedding, (axis(1) + axis(2)) / np.sqrt(2))
    with pytest.raises(IntegrityError), sessions.begin() as session:
        profile = session.get(ShopperProfile, buyer)
        profile.interest_embedding = [1]


def test_failed_query_encoding_recovers_and_cached_vectors_are_reused(checkout_db):
    sessions, (first, _) = checkout_db
    with TestClient(app) as client:
        buyer, headers = register(client)
        other, other_headers = register(client)
        for identity in (headers, other_headers):
            for term in ("  BOOTS ", "boots"):
                assert client.post("/api/v1/search-submissions", headers=identity, json={
                    "submission_id": str(uuid4()), "query": term,
                }).status_code == 204
    with sessions.begin() as session:
        add_product_embedding(session, first, axis(1))
        submissions = session.scalars(select(OutboxEvent)).all()
        for message in submissions:
            apply_homepage_event(session, EventEnvelope.model_validate(message))
    for shopper in (buyer, other):
        process(sessions, event("cart.item_added", product_id=int(first), shopper_id=shopper))

    calls = []

    def inference(request):
        calls.append(request.read())
        if len(calls) == 1:
            return httpx.Response(503)
        return httpx.Response(200, json={"model_version": MODEL_VERSION, "embedding": axis(2).tolist()})

    with httpx.Client(transport=httpx.MockTransport(inference)) as client:
        rebuild_profile(sessions, client, buyer)
        with sessions() as session:
            profile = session.get(ShopperProfile, buyer)
            assert profile.interest_embedding == axis(1).tolist()
            assert profile.next_refresh_at - profile.calculated_at == timedelta(seconds=15)
        rebuild_profile(sessions, client, buyer)
        rebuild_profile(sessions, client, other)
    assert len(calls) == 2 and all(b'"boots"' in body for body in calls)
    with sessions() as session:
        assert len(session.scalars(select(SearchPhraseEmbedding)).all()) == 1
        expected = (3 * axis(1) + 2 * axis(2)) / np.sqrt(13)
        assert np.allclose(session.get(ShopperProfile, buyer).interest_embedding, expected)
        assert np.allclose(session.get(ShopperProfile, other).interest_embedding, expected)
