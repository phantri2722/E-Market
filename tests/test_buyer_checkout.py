from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from time import sleep
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from backend.app.database import get_session
from backend.app.main import app
from backend.commerce.accounts import authentication
from backend.commerce.accounts.models import SessionRecord, User
from backend.commerce.catalog.models import Category, Inventory, Product, Shop
from backend.commerce.orders import service
from backend.commerce.orders.models import Checkout, OrderItem, Payment, PaymentAllocation, ShopOrder
from backend.messaging.outbox import OutboxEvent
from backend.messaging.rabbitmq import EventEnvelope, declare_topology
from backend.messaging.relay import relay_once

CHECKOUTS = "/api/v1/checkouts"
ORIGIN = {"Origin": "http://127.0.0.1:5173"}
SIGNING_KEY = "checkout-testing-signing-key-" * 3


@pytest.fixture
def checkout_db(event_sessions, monkeypatch):
    monkeypatch.setenv("EMARKET_APP_ORIGIN", ORIGIN["Origin"])
    monkeypatch.setenv("EMARKET_JWT_SIGNING_KEY", SIGNING_KEY)
    monkeypatch.setattr(authentication, "_limits", {})

    def scoped_session():
        with event_sessions() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_session, scoped_session)
    with event_sessions.begin() as session:
        category = Category(name="Accessories", slug="accessories")
        shops = [Shop(name=name, slug=name.lower(), province_code="HN") for name in ("Alpha", "Beta")]
        session.add_all([category, *shops])
        session.flush()
        products = [Product(shop_id=shop.id, category_id=category.id, name=name, description="", status="active",
                            unit_price=price) for shop, name, price in zip(shops, ("Hat", "Scarf"), (60, 40), strict=True)]
        session.add_all(products)
        session.flush()
        ids = [str(product.id) for product in products]
        session.add_all(Inventory(product_id=product.id, quantity=2) for product in products)
    return event_sessions, ids


def register(client):
    response = client.post("/api/v1/users", headers=ORIGIN, json={
        "email": f"checkout-{uuid4().hex}@example.com", "full_name": "Checkout Buyer", "password": "checkout password",
    })
    assert response.status_code == 201, response.text
    data = response.json()
    return int(data["user"]["id"]), ORIGIN | {"Authorization": f"Bearer {data['access_token']}"}


def reviewed_cart(client, headers, product_ids):
    for product_id in product_ids:
        result = client.post("/api/v1/cart/items", headers=headers, json={"product_id": product_id, "quantity": 1})
        assert result.status_code == 200, result.text
    return review(client.get("/api/v1/cart", headers=headers).json())


def review(cart):
    return {"confirmation_key": str(uuid4()), "items": [
        {key: item[key] for key in ("product_id", "quantity", "unit_price_vnd")}
        for group in cart["groups"] for item in group["items"]
    ]}


def pay(client, headers, body):
    return client.post(CHECKOUTS, headers=headers, json=body)


def assert_no_purchase(session):
    for model in (Checkout, ShopOrder, OrderItem, Payment, PaymentAllocation):
        assert session.scalar(select(func.count()).select_from(model)) == 0
    assert session.scalar(select(OutboxEvent).where(OutboxEvent.routing_key == "order.paid")) is None


def test_checkout_receipt_and_snapshots(checkout_db):
    sessions, products = checkout_db
    with TestClient(app) as client:
        _, headers = register(client)
        body = reviewed_cart(client, headers, products)
        created = pay(client, headers, body)
        assert created.status_code == 201, created.text
        receipt = created.json()
        assert created.headers["Location"] == f"{CHECKOUTS}/{receipt['checkout_id']}"
        assert created.headers["Cache-Control"] == "no-store"
        assert receipt["payment"]["amount_vnd"] == "100"
        assert [item["allocation_vnd"] for item in receipt["orders"]] == ["60", "40"]
        assert client.get("/api/v1/cart", headers=headers).json()["groups"] == []
        with sessions.begin() as session:
            orders = session.scalars(select(ShopOrder).order_by(ShopOrder.id)).all()
            events = session.scalars(select(OutboxEvent).where(OutboxEvent.routing_key == "order.paid")).all()
            assert all(order.status == "paid" for order in orders)
            assert {event.payload["shop_order_id"] for event in events} == {order.id for order in orders}
            assert len(events) == 2 and all(event.schema_version == 1 for event in events)
            assert [session.get(Inventory, int(product)).quantity for product in products] == [1, 1]
            product = session.get(Product, int(products[0]))
            product.name, product.unit_price, product.status = "New name", 200, "withdrawn"
            orders[0].status, orders[0].cancelled_at = "cancelled", datetime.now(UTC)
            session.get(PaymentAllocation, orders[0].id).reversed_at = datetime.now(UTC)
        fetched = client.get(created.headers["Location"], headers=headers)
        assert fetched.headers["Cache-Control"] == "no-store"
        assert fetched.json() == receipt
        assert receipt["orders"][0]["items"][0]["purchased_name"] == "Hat"
        assert receipt["orders"][0]["items"][0]["unit_price_vnd"] == "60"
        assert pay(client, headers, body).json() == receipt


def test_checkout_conflicts_and_reconfirmation(checkout_db):
    sessions, (first, second) = checkout_db
    with TestClient(app) as client:
        _, headers = register(client)
        body = reviewed_cart(client, headers, (first, second))
        with sessions.begin() as session:
            session.get(Product, int(first)).unit_price = 61
        changed = pay(client, headers, body)
        assert changed.status_code == 409 and changed.json()["code"] == "price_changed"
        assert changed.json()["cart"]["subtotal_vnd"] == "101"
        renewed = review(changed.json()["cart"])
        with sessions.begin() as session:
            session.get(Product, int(first)).unit_price = 62
        assert pay(client, headers, renewed).json()["code"] == "price_changed"
        client.patch(f"/api/v1/cart/items/{first}", headers=headers, json={"quantity": 2})
        updated = pay(client, headers, renewed).json()
        assert updated["code"] == "cart_changed"
        renewed = review(updated["cart"])
        with sessions.begin() as session:
            session.delete(session.get(Inventory, int(second)))
        assert pay(client, headers, renewed).json()["code"] == "items_unavailable"
        with sessions.begin() as session:
            session.add(Inventory(product_id=int(second), quantity=2))
            session.get(Product, int(first)).unit_price = service.MAX_AMOUNT
        changed_again = pay(client, headers, renewed).json()
        assert changed_again["code"] == "price_changed"
        assert pay(client, headers, review(changed_again["cart"])).json()["code"] == "total_out_of_range"
        with sessions.begin() as session:
            assert_no_purchase(session)
            assert [session.get(Inventory, int(product)).quantity for product in (first, second)] == [2, 2]
            session.get(Product, int(first)).unit_price = 62
        current = review(client.get("/api/v1/cart", headers=headers).json())
        assert pay(client, headers, current).json()["payment"]["amount_vnd"] == "164"


def parallel_confirm(*requests):
    barrier = Barrier(len(requests), timeout=5)

    def run(pair):
        with TestClient(app) as client:
            barrier.wait()
            return pay(client, *pair)

    with ThreadPoolExecutor(max_workers=len(requests)) as pool:
        return list(pool.map(run, requests))


def test_checkout_concurrent_replay_and_same_uuid_for_another_buyer(checkout_db):
    sessions, (first, second) = checkout_db
    with TestClient(app) as client:
        _, headers = register(client)
        body = reviewed_cart(client, headers, (first, second))
        a, b = parallel_confirm((headers, body), (headers, body | {"items": list(reversed(body["items"]))}))
        assert sorted([a.status_code, b.status_code]) == [200, 201]
        assert a.json() == b.json()
        assert a.headers["Location"] == b.headers["Location"]
        reviewed_cart(client, headers, (first,))
        assert pay(client, headers, body).json() == a.json()
        changed = pay(client, headers, body | {"items": body["items"][:1]})
        assert changed.status_code == 409 and changed.json()["code"] == "confirmation_key_conflict"
        with sessions() as session:
            assert session.scalar(select(func.count()).select_from(Payment)) == 1
            assert session.scalar(select(func.count()).select_from(ShopOrder)) == 2
            assert session.scalar(select(func.count()).select_from(OutboxEvent).where(OutboxEvent.routing_key == "order.paid")) == 2
            assert [session.get(Inventory, int(product)).quantity for product in (first, second)] == [1, 1]
        _, other = register(client)
        independent = reviewed_cart(client, other, (second,))
        assert pay(client, other, independent | {"confirmation_key": body["confirmation_key"]}).status_code == 201


def test_checkout_concurrent_last_unit(checkout_db):
    sessions, (first, _) = checkout_db
    with sessions.begin() as session:
        session.get(Inventory, int(first)).quantity = 1
    with TestClient(app) as client:
        buyers = [register(client)[1], register(client)[1]]
        contenders = [(headers, reviewed_cart(client, headers, (first,))) for headers in buyers]
    results = parallel_confirm(*contenders)
    assert sorted(result.status_code for result in results) == [201, 409]
    assert next(result for result in results if result.status_code == 409).json()["code"] == "items_unavailable"
    with sessions() as session:
        assert session.get(Inventory, int(first)).quantity == 0
        assert session.scalar(select(func.count()).select_from(Checkout)) == 1


def test_checkout_rechecks_session_expiry_after_waiting_for_buyer_lock(checkout_db, monkeypatch):
    sessions, (first, _) = checkout_db
    entered = Event()
    original_lock = service.lock_cart

    def track_lock(*args):
        entered.set()
        return original_lock(*args)

    def confirm():
        with TestClient(app) as client:
            return pay(client, headers, body)

    monkeypatch.setattr(service, "lock_cart", track_lock)
    with TestClient(app) as client:
        buyer_id, headers = register(client)
        body = reviewed_cart(client, headers, (first,))
    expires = datetime.now(UTC) + timedelta(seconds=1)
    with sessions.begin() as session:
        session.scalar(select(SessionRecord).where(SessionRecord.user_id == buyer_id)).expires_at = expires
    with ThreadPoolExecutor(max_workers=1) as pool:
        with sessions.begin() as session:
            session.get(User, buyer_id, with_for_update={"key_share": True})
            result = pool.submit(confirm)
            assert entered.wait(0.9)
            sleep(max(0, (expires - datetime.now(UTC)).total_seconds()) + 0.05)
        assert result.result(timeout=5).status_code == 401
    with sessions() as session:
        assert_no_purchase(session)


def test_checkout_rolls_back_decline_and_event_failure(checkout_db, monkeypatch):
    sessions, products = checkout_db
    append = service.append_event

    def fail_after_insert(db, *args):
        append(db, *args)
        db.flush()
        raise RuntimeError("interrupt checkout")

    with TestClient(app) as client:
        _, headers = register(client)
        body = reviewed_cart(client, headers, products)
        for function, replacement, status in (("simulate_payment", lambda _: False, 409),
                                               ("append_event", fail_after_insert, 500)):
            with monkeypatch.context() as patch:
                patch.setattr(service, function, replacement)
                result = pay(client, headers, body)
            assert result.status_code == status, result.text
            if status == 409:
                assert result.json()["code"] == "payment_declined"
            with sessions() as session:
                assert_no_purchase(session)
                assert [session.get(Inventory, int(product)).quantity for product in products] == [2, 2]
            assert review(client.get("/api/v1/cart", headers=headers).json())["items"] == body["items"]
        assert pay(client, headers, body).status_code == 201


def test_checkout_events_deliver_after_broker_recovers(checkout_db, broker, monkeypatch):
    sessions, products = checkout_db
    channel, publisher = broker
    monkeypatch.setenv("AMQP_URL", "amqp://127.0.0.1:1/%2F")
    with TestClient(app) as client:
        _, headers = register(client)
        created = pay(client, headers, reviewed_cart(client, headers, products))
        assert created.status_code == 201, created.text
    paid_ids = {int(order["shop_order_id"]) for order in created.json()["orders"]}
    with sessions.begin() as session:
        events = session.scalars(select(OutboxEvent)).all()
        assert all(event.published_at is None for event in events)
        # Cart additions share this queue. Only this test's paid events remain pending.
        for event in events:
            if event.routing_key == "cart.item_added":
                event.published_at = datetime.now(UTC)
    queue = "homepage.events"
    assert relay_once(sessions, publisher) == 0
    with sessions.begin() as session:
        events = session.scalars(select(OutboxEvent).where(OutboxEvent.routing_key == "order.paid")).all()
        for event in events:
            assert event.publish_attempts == 1 and event.published_at is None
            event.next_publish_at = datetime.now(UTC)
    declare_topology(channel, (queue,))
    try:
        assert relay_once(sessions, publisher) == len(paid_ids)
        delivered = set()
        for _ in paid_ids:
            method, _, payload = channel.basic_get(queue, auto_ack=True)
            assert method.routing_key == "order.paid"
            delivered.add(EventEnvelope.model_validate_json(payload).payload["shop_order_id"])
        assert delivered == paid_ids
    finally:
        channel.queue_delete(queue)


def test_checkout_validation_authorization_and_openapi(checkout_db):
    sessions, (first, _) = checkout_db
    with TestClient(app) as client:
        _, buyer = register(client)
        other_id, other = register(client)
        body = reviewed_cart(client, buyer, (first,))
        assert pay(client, ORIGIN, body).status_code == 401
        assert pay(client, buyer | {"Origin": "https://other.example"}, body).status_code == 403
        claims = jwt.decode(buyer["Authorization"].split()[1], options={"verify_signature": False})
        claims.update(iat=1, exp=2)
        expired = jwt.encode(claims, SIGNING_KEY, algorithm="HS256", headers={"typ": authentication.JWT_TYPE})
        assert pay(client, ORIGIN | {"Authorization": f"Bearer {expired}"}, body).status_code == 401
        line = body["items"][0]
        for variation in ({"confirmation_key": "wrong"}, {"items": []}, {"items": [line, line]},
                          {"items": [line | {"quantity": True}]}, {"items": [line | {"unit_price_vnd": 60}]},
                          {"items": [line | {"unit_price_vnd": str(service.MAX_AMOUNT + 1)}]}):
            invalid = pay(client, buyer, body | variation)
            assert invalid.status_code == 422 and invalid.headers["Cache-Control"] == "no-store"
        created = pay(client, buyer, body)
        assert created.status_code == 201, created.text
        assert client.get(created.headers["Location"], headers=other).status_code == 404
        assert client.get(f"{CHECKOUTS}/{service.MAX_AMOUNT}", headers=buyer).status_code == 404
        assert client.get(f"{CHECKOUTS}/{service.MAX_AMOUNT + 1}", headers=buyer).status_code == 422
        with sessions.begin() as session:
            session.get(User, other_id).role = "seller"
        assert pay(client, other, body).status_code == 403
        spec = client.get("/openapi.json").json()["paths"][CHECKOUTS]["post"]
        assert spec["security"] == [{"BuyerAccessToken": []}]
        for code in ("200", "201"):
            assert set(spec["responses"][code]["headers"]) == {"Cache-Control", "Location"}


def test_checkout_database_rejects_invalid_purchase_links(checkout_db):
    sessions, products = checkout_db
    with TestClient(app) as client:
        buyer_id, headers = register(client)
        _, other = register(client)
        body = reviewed_cart(client, headers, products)
        first = pay(client, headers, body).json()
        second = pay(client, other, reviewed_cart(client, other, products)).json()
    checkout_id, other_checkout_id = int(first["checkout_id"]), int(second["checkout_id"])
    order_id = int(first["orders"][0]["shop_order_id"])
    shop_id = int(first["orders"][0]["shop_id"])
    with pytest.raises(IntegrityError), sessions.begin() as session:
        current = session.get(Checkout, checkout_id)
        session.add(Checkout(buyer_id=buyer_id, confirmation_key=current.confirmation_key, confirmation_fingerprint="same"))
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.add(ShopOrder(checkout_id=checkout_id, shop_id=shop_id))
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.get(ShopOrder, order_id).status = "completed"
    with pytest.raises(IntegrityError), sessions.begin() as session:
        session.get(PaymentAllocation, order_id).checkout_id = other_checkout_id
