from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.main import app
from backend.commerce.accounts import authentication
from backend.commerce.accounts.models import User
from backend.commerce.catalog.models import Inventory, Product
from backend.commerce.orders import queries, service
from backend.commerce.orders.models import OrderItem, Payment, PaymentAllocation, ShopOrder
from backend.messaging.outbox import OutboxEvent
from backend.messaging.rabbitmq import EventEnvelope, declare_topology
from backend.messaging.relay import relay_once

from test_buyer_checkout import ORIGIN, SIGNING_KEY, checkout_db, pay, register, reviewed_cart

ORDERS = "/api/v1/orders"
CANCELLED = "order.cancelled"


def purchase(client, buyer, products):
    result = pay(client, buyer, reviewed_cart(client, buyer, products))
    assert result.status_code == 201, result.text
    return result.json()


def cancel(client, buyer, order_id):
    return client.post(f"{ORDERS}/{order_id}/cancel", headers=buyer)


def cancelled_events(session):
    return session.scalars(select(OutboxEvent).where(OutboxEvent.routing_key == CANCELLED)).all()


def test_history_pagination_and_order_snapshots(checkout_db):
    sessions, (first, second) = checkout_db
    with TestClient(app) as client:
        _, buyer = register(client)
        empty = client.get(ORDERS, headers=buyer)
        assert empty.status_code == 200 and empty.headers["Cache-Control"] == "no-store"
        assert empty.json() == {"items": [], "next_before_order_id": None}
        receipt = purchase(client, buyer, (first, second))
        original, sibling = [order["shop_order_id"] for order in receipt["orders"]]
        page = client.get(ORDERS, headers=buyer, params={"limit": 1}).json()
        assert page["next_before_order_id"] == sibling
        assert [order["order_id"] for order in page["items"]] == [sibling]
        with sessions.begin() as session:
            product = session.get(Product, int(first))
            product.name, product.unit_price, product.status = "Edited hat", 600, "withdrawn"
        newer = purchase(client, buyer, (second,))["orders"][0]["shop_order_id"]
        next_page = client.get(ORDERS, headers=buyer, params={"limit": 1, "before_order_id": sibling}).json()
        assert next_page["next_before_order_id"] is None
        assert [order["order_id"] for order in next_page["items"]] == [original]
        assert [order["order_id"] for order in client.get(ORDERS, headers=buyer).json()["items"]] == [newer, sibling, original]
        response = client.get(f"{ORDERS}/{original}", headers=buyer)
        assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
        detail = response.json()
        assert detail["checkout_id"] == receipt["checkout_id"]
        assert detail["shop"]["name"] == "Alpha" and detail["status"] == "paid"
        assert detail["allocation"] == {"amount_vnd": "60", "reversed_at": None}
        assert detail["items"] == receipt["orders"][0]["items"]
        assert detail["items"][0]["purchased_name"] == "Hat"


def test_orders_authorization_validation_and_contract(checkout_db):
    sessions, (first, _) = checkout_db
    with TestClient(app) as client:
        _, buyer = register(client)
        other_id, other = register(client)
        order_id = purchase(client, buyer, (first,))["orders"][0]["shop_order_id"]
        anonymous = client.get(ORDERS)
        assert anonymous.status_code == 401 and anonymous.headers["Cache-Control"] == "no-store"
        assert cancel(client, buyer | {"Origin": "https://other.example"}, order_id).status_code == 403
        assert client.get(ORDERS, headers=other).json()["items"] == []
        for actor, identifier in ((other, order_id), (buyer, str(service.MAX_AMOUNT))):
            read = client.get(f"{ORDERS}/{identifier}", headers=actor)
            write = cancel(client, actor, identifier)
            assert read.status_code == write.status_code == 404
            assert read.json() == write.json() == {"detail": "Order not found"}
        for params in ({"limit": 0}, {"limit": 51}, {"before_order_id": "0"},
                       {"before_order_id": str(service.MAX_AMOUNT + 1)}):
            response = client.get(ORDERS, headers=buyer, params=params)
            assert response.status_code == 422 and response.headers["Cache-Control"] == "no-store"
        for identifier in ("01", str(service.MAX_AMOUNT + 1)):
            assert cancel(client, buyer, identifier).status_code == 422
        claims = jwt.decode(buyer["Authorization"].split()[1], options={"verify_signature": False})
        claims.update(iat=1, exp=2)
        expired = jwt.encode(claims, SIGNING_KEY, algorithm="HS256", headers={"typ": authentication.JWT_TYPE})
        assert cancel(client, ORIGIN | {"Authorization": f"Bearer {expired}"}, order_id).status_code == 401
        assert cancel(client, buyer, order_id).status_code == 200
        assert cancel(client, other, order_id).status_code == 404
        with sessions.begin() as session:
            session.get(User, other_id).role = "seller"
        assert client.get(ORDERS, headers=other).status_code == 403
        paths = client.get("/openapi.json").json()["paths"]
        for path, method in ((ORDERS, "get"), (ORDERS + "/{order_id}", "get"), (ORDERS + "/{order_id}/cancel", "post")):
            operation = paths[path][method]
            assert operation["security"] == [{"BuyerAccessToken": []}]
            assert "Cache-Control" in operation["responses"]["200"]["headers"]
            assert "Cache-Control" in operation["responses"]["422"]["headers"]


def test_concurrent_cancellations_restore_one_order_only(checkout_db):
    sessions, (first, second) = checkout_db
    with TestClient(app) as client:
        _, buyer = register(client)
        receipt = purchase(client, buyer, (first, second))
    target, sibling = [order["shop_order_id"] for order in receipt["orders"]]
    barrier = Barrier(2, timeout=5)

    def submit(_):
        with TestClient(app) as client:
            barrier.wait()
            return cancel(client, buyer, target)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first_reply, second_reply = pool.map(submit, range(2))
    assert first_reply.status_code == second_reply.status_code == 200, first_reply.text
    assert first_reply.headers["Cache-Control"] == "no-store"
    result = first_reply.json()
    assert result == second_reply.json()
    assert result["status"] == "cancelled" and result["cancelled_at"] == result["allocation"]["reversed_at"]
    assert result["allocation"]["amount_vnd"] == "60"
    with sessions() as session:
        assert session.get(Inventory, int(first)).quantity == 2
        assert session.get(Inventory, int(second)).quantity == 1
        assert session.get(ShopOrder, int(sibling)).status == "paid"
        assert session.get(ShopOrder, int(sibling)).cancelled_at is None
        assert session.get(PaymentAllocation, int(sibling)).reversed_at is None
        assert session.get(Payment, int(receipt["checkout_id"])).amount == 100
        assert [event.payload for event in cancelled_events(session)] == [{"shop_order_id": int(target)}]
    with TestClient(app) as client:
        assert cancel(client, buyer, target).json() == result
        assert client.get(f"/api/v1/checkouts/{receipt['checkout_id']}", headers=buyer).json() == receipt


def test_cancellation_rolls_back_and_restores_missing_withdrawn_inventory(checkout_db, monkeypatch):
    sessions, (first, _) = checkout_db
    append = service.append_event

    def fail_after_event(session, *args):
        append(session, *args)
        session.flush()
        raise RuntimeError("interrupt cancellation")

    with TestClient(app) as client:
        _, buyer = register(client)
        order_id = purchase(client, buyer, (first,))["orders"][0]["shop_order_id"]
        with sessions.begin() as session:
            session.get(Inventory, int(first)).quantity = queries.MAX_INVENTORY
        conflict = cancel(client, buyer, order_id)
        assert conflict.status_code == 409 and conflict.json()["code"] == "inventory_capacity_exceeded"
        with sessions.begin() as session:
            assert session.get(Inventory, int(first)).quantity == queries.MAX_INVENTORY
            assert not cancelled_events(session)
            session.get(Product, int(first)).status = "withdrawn"
            session.delete(session.get(Inventory, int(first)))
        with monkeypatch.context() as patch:
            patch.setattr(service, "append_event", fail_after_event)
            result = cancel(client, buyer, order_id)
            assert result.status_code == 500 and result.headers["Cache-Control"] == "no-store"
        with sessions() as session:
            assert session.get(Inventory, int(first)) is None
            assert session.get(ShopOrder, int(order_id)).status == "paid"
            assert session.get(PaymentAllocation, int(order_id)).reversed_at is None
            assert not cancelled_events(session)
        assert cancel(client, buyer, order_id).status_code == 200
        with sessions() as session:
            assert session.get(Inventory, int(first)).quantity == 1
            assert session.get(Product, int(first)).status == "withdrawn"


def test_cancellation_rejects_partial_restock_and_incomplete_purchase_records(checkout_db):
    sessions, (first, _) = checkout_db
    with sessions.begin() as session:
        original = session.get(Product, int(first))
        product = Product(shop_id=original.shop_id, category_id=original.category_id, name="Gloves",
                          description="", status="active", unit_price=20)
        session.add(product)
        session.flush()
        second = product.id
        session.add(Inventory(product_id=second, quantity=2))
    with TestClient(app) as client:
        _, buyer = register(client)
        order_id = int(purchase(client, buyer, (first, str(second)))["orders"][0]["shop_order_id"])
        with sessions.begin() as session:
            session.get(Inventory, second).quantity = queries.MAX_INVENTORY
        assert cancel(client, buyer, order_id).json()["code"] == "inventory_capacity_exceeded"
        with sessions.begin() as session:
            assert session.get(Inventory, int(first)).quantity == 1
            assert session.get(Inventory, second).quantity == queries.MAX_INVENTORY
            session.delete(session.scalar(select(OrderItem).where(OrderItem.shop_order_id == order_id,
                                                                   OrderItem.product_id == second)))
        assert cancel(client, buyer, order_id).status_code == 500
        with sessions() as session:
            assert session.get(Inventory, int(first)).quantity == 1
            assert session.get(ShopOrder, order_id).status == "paid"
            assert session.get(PaymentAllocation, order_id).reversed_at is None
            assert not cancelled_events(session)


@pytest.mark.parametrize("winner", ["dispatch", "cancel"])
def test_cancellation_serializes_with_dispatch(checkout_db, monkeypatch, winner):
    sessions, (first, _) = checkout_db
    with TestClient(app) as client:
        _, buyer = register(client)
        order_id = purchase(client, buyer, (first,))["orders"][0]["shop_order_id"]
    locked = Event()
    contender = Event()
    original = queries.lock_buyer_order

    def observe_cancel(*args):
        if winner == "dispatch":
            contender.set()
        order = original(*args)
        if winner == "cancel":
            locked.set()
            assert contender.wait(5)
        return order

    def dispatch():
        with sessions.begin() as session:
            if winner == "cancel":
                contender.set()
            order = session.get(ShopOrder, int(order_id), with_for_update=True)
            if winner == "dispatch":
                locked.set()
                assert contender.wait(5)
            if order.status != "paid":
                return False
            order.status, order.dispatched_at = "shipping", datetime.now(UTC)
            return True

    def send_cancel():
        with TestClient(app) as client:
            return cancel(client, buyer, order_id)

    monkeypatch.setattr(queries, "lock_buyer_order", observe_cancel)
    with ThreadPoolExecutor(max_workers=2) as pool:
        if winner == "dispatch":
            dispatched = pool.submit(dispatch)
            assert locked.wait(5)
            cancelled = pool.submit(send_cancel)
        else:
            cancelled = pool.submit(send_cancel)
            assert locked.wait(5)
            dispatched = pool.submit(dispatch)
        result = cancelled.result(timeout=5)
        assert dispatched.result(timeout=5) is (winner == "dispatch")
    with sessions.begin() as session:
        order = session.get(ShopOrder, int(order_id))
        if winner == "dispatch":
            assert result.status_code == 409 and result.json()["code"] == "order_not_cancellable"
            assert order.status == "shipping" and session.get(Inventory, int(first)).quantity == 1
            assert session.get(PaymentAllocation, int(order_id)).reversed_at is None
            assert not cancelled_events(session)
            order.status, order.delivered_at = "completed", order.dispatched_at + timedelta(seconds=1)
        else:
            assert result.status_code == 200 and order.status == "cancelled"
            assert session.get(Inventory, int(first)).quantity == 2
            assert len(cancelled_events(session)) == 1
    if winner == "dispatch":
        with TestClient(app) as client:
            completed = client.get(f"{ORDERS}/{order_id}", headers=buyer).json()
            assert completed["status"] == "completed" and completed["dispatched_at"] and completed["delivered_at"]
            assert client.get(ORDERS, headers=buyer).json()["items"][0]["status"] == "completed"
            assert cancel(client, buyer, order_id).status_code == 409


def test_checkout_and_cancellation_share_stock_locks(checkout_db):
    sessions, products = checkout_db
    with TestClient(app) as client:
        _, original = register(client)
        _, other = register(client)
        existing = purchase(client, original, products)
        order_id = existing["orders"][0]["shop_order_id"]
        review = reviewed_cart(client, other, products)
    barrier = Barrier(2, timeout=5)

    def submit(operation):
        with TestClient(app) as client:
            barrier.wait()
            return operation(client)

    with ThreadPoolExecutor(max_workers=2) as pool:
        cancellations, purchases = pool.map(submit, (
            lambda client: cancel(client, original, order_id),
            lambda client: pay(client, other, review),
        ))
    assert cancellations.status_code == 200 and purchases.status_code == 201
    with sessions() as session:
        assert [session.get(Inventory, int(product)).quantity for product in products] == [1, 0]
        assert len(cancelled_events(session)) == 1


def test_cancellation_outbox_routes_after_queue_is_enabled(checkout_db, broker, monkeypatch):
    sessions, (first, _) = checkout_db
    channel, publisher = broker
    monkeypatch.setenv("AMQP_URL", "amqp://127.0.0.1:1/%2F")
    with TestClient(app) as client:
        _, buyer = register(client)
        order_id = purchase(client, buyer, (first,))["orders"][0]["shop_order_id"]
        assert cancel(client, buyer, order_id).status_code == 200
    with sessions.begin() as session:
        for event in session.scalars(select(OutboxEvent).where(OutboxEvent.routing_key != CANCELLED)):
            event.published_at = datetime.now(UTC)
    assert relay_once(sessions, publisher) == 0
    with sessions.begin() as session:
        event, = cancelled_events(session)
        assert event.published_at is None and event.publish_attempts == 1
        event.next_publish_at = datetime.now(UTC)
        event_id = event.event_id
    queue = "homepage.events"
    declare_topology(channel, (queue,))
    try:
        assert relay_once(sessions, publisher) == 1
        method, _, raw = channel.basic_get(queue, auto_ack=True)
        assert method.routing_key == CANCELLED
        event = EventEnvelope.model_validate_json(raw)
        assert event.event_id == event_id and event.schema_version == 1
        assert event.payload == {"shop_order_id": int(order_id)}
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(OutboxEvent).where(
                OutboxEvent.routing_key == CANCELLED, OutboxEvent.published_at.is_not(None),
            )) == 1
    finally:
        channel.queue_delete(queue)
