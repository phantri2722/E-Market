from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pika.exceptions import AMQPConnectionError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from backend.app.main import app
from backend.commerce.orders.models import Payment, ShopOrder
from backend.discovery.homepage import worker
from backend.discovery.homepage.events import apply_homepage_event
from backend.discovery.homepage.models import DailyProductPopularity, OrderProductContribution, ProductActivity, ProductPopularityRank
from backend.discovery.homepage.ranking import publish_ranking
from backend.discovery.search.models import ProcessedEvent
from backend.messaging.consumer import ATTEMPT_HEADER
from backend.messaging.outbox import OutboxEvent
from backend.messaging.rabbitmq import (
    DISCOVERY_EXCHANGE, HOMEPAGE_DEAD_LETTER_QUEUE, HOMEPAGE_QUEUE, EventEnvelope, connect, declare_topology,
)
from backend.messaging.relay import relay_once

from test_buyer_checkout import checkout_db, pay, register, reviewed_cart

TODAY = datetime(2026, 12, 8, tzinfo=UTC)


def envelope(key, occurred=TODAY, **payload):
    return EventEnvelope(event_id=uuid4(), routing_key=key, schema_version=1, occurred_at=occurred, payload=payload)


def _apply(sessions, *events):
    with sessions.begin() as session:
        return [apply_homepage_event(session, event) for event in events]


def test_activity_events_deduplicate_by_actor_action_product_and_utc_day(checkout_db):
    sessions, (first, second) = checkout_db
    with TestClient(app) as client:
        buyer, _ = register(client)
    p = int(first)
    guest = str(uuid4())
    original = envelope("product.viewed", product_id=p, guest_session_id=guest)
    assert _apply(sessions, original, original) == [True, False]
    _apply(sessions, envelope("product.viewed", product_id=p, guest_session_id=guest),
           envelope("product.viewed", TODAY + timedelta(days=1), product_id=p, guest_session_id=guest),
           envelope("product.viewed", product_id=int(second), guest_session_id=guest),
           envelope("product.viewed", product_id=p, shopper_id=buyer),
           envelope("cart.item_added", product_id=p, shopper_id=buyer),
           envelope("cart.item_added", product_id=p, shopper_id=buyer))
    with sessions() as session:
        first_day = session.get(DailyProductPopularity, (p, TODAY.date()))
        assert (first_day.unique_viewers, first_day.unique_cart_adders, first_day.valid_paid_orders) == (2, 1, 0)
        assert session.get(DailyProductPopularity, (p, (TODAY + timedelta(days=1)).date())).unique_viewers == 1
        assert session.get(DailyProductPopularity, (int(second), TODAY.date())).unique_viewers == 1
        assert session.scalar(select(func.count()).select_from(ProductActivity)) == 7
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.add(ProductActivity(event_id=uuid4(), product_id=p, action="view", occurred_at=TODAY))


@pytest.mark.parametrize("deliver_paid_first", [True, False])
def test_order_reconciliation_uses_paid_date_and_current_status(checkout_db, deliver_paid_first):
    sessions, products = checkout_db
    with TestClient(app) as client:
        buyer_id, buyer = register(client)
        first, second = products
        review = reviewed_cart(client, buyer, products)
        updated = client.patch(f"/api/v1/cart/items/{first}", headers=buyer, json={"quantity": 2}).json()
        for item in review["items"]:
            if item["product_id"] == first:
                item["quantity"] = 2
        assert len(updated["groups"]) == 2
        receipt = pay(client, buyer, review).json()
        target, sibling = [int(order["shop_order_id"]) for order in receipt["orders"]]
        with sessions.begin() as session:
            session.get(Payment, int(receipt["checkout_id"])).paid_at = TODAY
            order = session.get(ShopOrder, sibling)
            order.status, order.dispatched_at = "shipping", TODAY
        delayed = envelope("order.paid", TODAY + timedelta(days=1), shop_order_id=target)
        _apply(sessions, envelope("order.paid", shop_order_id=sibling),
               envelope("product.viewed", product_id=int(first), shopper_id=buyer_id),
               envelope("cart.item_added", product_id=int(first), shopper_id=buyer_id))
        if deliver_paid_first:
            _apply(sessions, delayed, envelope("order.paid", shop_order_id=target))
            with sessions() as session:
                assert session.get(DailyProductPopularity, (int(first), TODAY.date())).valid_paid_orders == 1
        assert client.post(f"/api/v1/orders/{target}/cancel", headers=buyer).status_code == 200
        cancelled = envelope("order.cancelled", TODAY + timedelta(days=3), shop_order_id=target)
        _apply(sessions, cancelled, cancelled, delayed, envelope("order.paid", shop_order_id=target))
        with sessions.begin() as session:
            order = session.get(ShopOrder, sibling)
            order.status, order.delivered_at = "completed", TODAY + timedelta(hours=1)
        _apply(sessions, envelope("order.paid", shop_order_id=sibling))

    with sessions() as session:
        first_day = session.get(DailyProductPopularity, (int(first), TODAY.date()))
        assert (first_day.unique_viewers, first_day.unique_cart_adders, first_day.valid_paid_orders) == (1, 1, 0)
        assert session.get(DailyProductPopularity, (int(second), TODAY.date())).valid_paid_orders == 1
        assert session.get(OrderProductContribution, (sibling, int(second))).paid_utc_day == TODAY.date()
        assert session.get(OrderProductContribution, (target, int(first))) is None


def test_distinct_events_for_same_order_serialize_with_cancellation(checkout_db):
    sessions, (first, _) = checkout_db
    with TestClient(app) as client:
        _, buyer = register(client)
        receipt = pay(client, buyer, reviewed_cart(client, buyer, (first,))).json()
        target = int(receipt["orders"][0]["shop_order_id"])

    barrier = Barrier(3, timeout=5)

    def receive_paid():
        barrier.wait()
        _apply(sessions, envelope("order.paid", shop_order_id=target))

    def cancel():
        with TestClient(app) as client:
            barrier.wait()
            assert client.post(f"/api/v1/orders/{target}/cancel", headers=buyer).status_code == 200

    with ThreadPoolExecutor(max_workers=3) as pool:
        paid_a, paid_b, cancellation = [pool.submit(call) for call in (receive_paid, receive_paid, cancel)]
        for result in (paid_a, paid_b, cancellation):
            result.result(timeout=5)
    _apply(sessions, envelope("order.cancelled", shop_order_id=target))
    with sessions.begin() as session:
        assert session.scalar(select(func.count()).select_from(OrderProductContribution)) == 0
        assert session.scalar(select(func.coalesce(func.sum(DailyProductPopularity.valid_paid_orders), 0))) == 0
        assert publish_ranking(session, datetime.now(UTC))[1] == 0
        assert session.scalar(select(func.count()).select_from(ProductPopularityRank)) == 0


def test_broker_recovery_ack_after_commit_and_retries(checkout_db, broker, monkeypatch):
    sessions, (first, _) = checkout_db
    channel, publisher = broker
    monkeypatch.setenv("AMQP_URL", "amqp://127.0.0.1:1/%2F")
    with pytest.raises(AMQPConnectionError):
        connect()
    with TestClient(app) as client:
        _, buyer = register(client)
        receipt = pay(client, buyer, reviewed_cart(client, buyer, (first,))).json()
        target = int(receipt["orders"][0]["shop_order_id"])
        assert client.post(f"/api/v1/orders/{target}/cancel", headers=buyer).status_code == 200
    assert relay_once(sessions, publisher) == 0
    with sessions.begin() as session:
        events = session.scalars(select(OutboxEvent)).all()
        assert len(events) == 3 and all(event.published_at is None for event in events)
        for event in events:
            event.next_publish_at = datetime.now(UTC)

    declare_topology(channel, (HOMEPAGE_QUEUE,))
    try:
        assert relay_once(sessions, publisher) == 3
        # Commit the first delivery, then requeue it to simulate losing the acknowledgment.
        method, _, body = channel.basic_get(HOMEPAGE_QUEUE)
        event = EventEnvelope.model_validate_json(body)
        _apply(sessions, event)
        channel.basic_nack(method.delivery_tag, requeue=True)
        while worker.consume_once(sessions, channel, publisher):
            pass
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(ProductActivity)) == 1
            assert session.scalar(select(func.count()).select_from(OrderProductContribution)) == 0

        bad = envelope("order.paid", shop_order_id="invalid")
        delays = []
        monkeypatch.setattr(worker, "sleep", delays.append)
        publisher.publish(DISCOVERY_EXCHANGE, bad.routing_key, bad.model_dump_json().encode(), str(bad.event_id))
        while worker.consume_once(sessions, channel, publisher):
            pass
        method, properties, body = channel.basic_get(HOMEPAGE_DEAD_LETTER_QUEUE, auto_ack=True)
        assert method and properties.headers[ATTEMPT_HEADER] == 5
        assert EventEnvelope.model_validate_json(body) == bad and delays == [1, 2, 4, 8]
        with sessions() as session:
            assert session.get(ProcessedEvent, (HOMEPAGE_QUEUE, bad.event_id)) is None
    finally:
        channel.queue_delete(HOMEPAGE_QUEUE)
        channel.queue_delete(HOMEPAGE_DEAD_LETTER_QUEUE)
