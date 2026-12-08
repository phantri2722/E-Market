from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from backend.app.database import get_session
from backend.app.main import app
from backend.commerce.accounts import authentication
from backend.commerce.accounts.models import User
from backend.commerce.cart import service
from backend.commerce.cart import queries as cart_queries
from backend.commerce.cart.models import CartItem
from backend.commerce.catalog.models import Category, Inventory, Product, ProductImage, Shop
from backend.messaging.outbox import OutboxEvent
from backend.messaging.rabbitmq import EventEnvelope, declare_topology
from backend.messaging.relay import relay_once

CART = "/api/v1/cart"
ITEMS = f"{CART}/items"
ORIGIN = {"Origin": "http://127.0.0.1:5173"}
SIGNING_KEY = "cart-testing-signing-key-" * 3
HOMEPAGE_QUEUE = "homepage.events"


@pytest.fixture(autouse=True)
def cart_settings(monkeypatch):
    monkeypatch.setenv("EMARKET_APP_ORIGIN", ORIGIN["Origin"])
    monkeypatch.setenv("EMARKET_JWT_SIGNING_KEY", SIGNING_KEY)
    monkeypatch.setattr(authentication, "_limits", {})


def register(client):
    result = client.post("/api/v1/users", headers=ORIGIN, json={
        "email": f"cart-{uuid4().hex}@example.com", "full_name": "Cart Buyer", "password": "long test password",
    })
    assert result.status_code == 201, result.text
    account = result.json()
    return int(account["user"]["id"]), ORIGIN | {"Authorization": f"Bearer {account['access_token']}"}


def products(session):
    suffix = uuid4().hex
    category = Category(name="Cart category", slug=f"cart-{suffix}")
    shops = [Shop(name=name, slug=f"{name.lower()}-{suffix}", province_code="HN") for name in ("Zeta", "Alpha")]
    session.add_all([category, *shops])
    session.flush()
    first, second, third = (
        Product(name=name, shop_id=shop.id, category_id=category.id, description="", unit_price=price, status="active")
        for name, shop, price in (("Hat", shops[0], 120), ("Scarf", shops[1], 90), ("Gloves", shops[1], 50))
    )
    session.add_all([first, second, third])
    session.flush()
    session.add_all([Inventory(product_id=p.id, quantity=5) for p in (first, second, third)])
    session.add(ProductImage(product_id=first.id, url="https://example.com/cart.png", position=0))
    session.commit()
    return str(first.id), str(second.id), str(third.id)


def add(client, headers, product_id, quantity=1):
    return client.post(ITEMS, headers=headers, json={"product_id": product_id, "quantity": quantity})


def cart_body(response):
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def test_cart_groups_quantities_and_live_prices(catalog):
    client, session = catalog
    first, second, third = products(session)
    buyer_id, headers = register(client)
    empty = {"groups": [], "subtotal_vnd": "0"}
    assert cart_body(client.get(CART, headers=headers)) == empty
    for product_id in (first, first, third, second):
        cart_body(add(client, headers, product_id))
    cart = cart_body(client.patch(f"{ITEMS}/{third}", headers=headers, json={"quantity": 2}))
    assert [group["shop"]["name"] for group in cart["groups"]] == ["Alpha", "Zeta"]
    assert [item["product_id"] for item in cart["groups"][0]["items"]] == [second, third]
    assert cart["groups"][0]["subtotal_vnd"] == "190"
    assert cart["subtotal_vnd"] == "430"
    assert cart["groups"][1]["items"][0]["primary_image_url"] == "https://example.com/cart.png"

    session.get(Product, int(first)).unit_price = 200
    session.get(Inventory, int(first)).quantity = 1
    session.get(Product, int(second)).status = "withdrawn"
    session.delete(session.get(Inventory, int(third)))
    session.commit()
    cart = cart_body(client.get(CART, headers=headers))
    assert cart["subtotal_vnd"] == "0"
    withdrawn, no_inventory = cart["groups"][0]["items"]
    assert (withdrawn["availability"], withdrawn["available_quantity"]) == ("unavailable", 0)
    assert (no_inventory["availability"], no_inventory["available_quantity"]) == ("insufficient_stock", 0)
    low_stock = cart["groups"][1]["items"][0]
    assert (low_stock["availability"], low_stock["available_quantity"]) == ("insufficient_stock", 1)
    assert (low_stock["unit_price_vnd"], low_stock["line_total_vnd"]) == ("200", "400")
    assert client.patch(f"{ITEMS}/{second}", headers=headers, json={"quantity": 1}).json()["code"] == "product_unavailable"
    assert cart_body(client.patch(f"{ITEMS}/{first}", headers=headers, json={"quantity": 1}))["subtotal_vnd"] == "200"
    for product_id in (first, second, third):
        updated = cart_body(client.delete(f"{ITEMS}/{product_id}", headers=headers))
    assert updated == cart_body(client.delete(f"{ITEMS}/{first}", headers=headers)) == empty
    events = session.scalars(select(OutboxEvent).where(OutboxEvent.payload["shopper_id"].astext == str(buyer_id))).all()
    assert sorted(event.payload["product_id"] for event in events) == sorted(map(int, (first, first, second, third)))
    assert all(event.routing_key == "cart.item_added" and event.schema_version == 1 for event in events)


def test_cart_auth_scope_origin_and_validation(catalog):
    client, session = catalog
    first, _, _ = products(session)
    buyer_id, buyer = register(client)
    other_id, other = register(client)
    assert cart_body(add(client, buyer, first))["groups"]
    assert cart_body(client.get(CART, headers=other))["groups"] == []
    assert client.patch(f"{ITEMS}/{first}", headers=other, json={"quantity": 2}).status_code == 404
    assert cart_body(client.delete(f"{ITEMS}/{first}", headers=other))["groups"] == []
    bad_origin = add(client, buyer | {"Origin": "https://other.example"}, first)
    assert bad_origin.status_code == 403 and bad_origin.headers["Cache-Control"] == "no-store"
    anonymous = client.get(CART)
    assert anonymous.status_code == 401 and anonymous.headers["Cache-Control"] == "no-store"
    seller = session.get(User, other_id)
    seller.role = "seller"
    session.commit()
    assert client.get(CART, headers=other).status_code == 403
    claims = jwt.decode(buyer["Authorization"].split()[1], options={"verify_signature": False})
    claims.update(iat=1, exp=2)
    expired = jwt.encode(claims, SIGNING_KEY, algorithm="HS256", headers={"typ": authentication.JWT_TYPE})
    assert add(client, ORIGIN | {"Authorization": f"Bearer {expired}"}, first).status_code == 401
    for quantity in (0, -1, 2_147_483_648, "2", True, 1.5):
        assert add(client, buyer, first, quantity).status_code == 422
    for product_id in (0, int(first), "01", "9223372036854775808"):
        assert add(client, buyer, product_id).status_code == 422
    assert client.delete(f"{ITEMS}/9223372036854775808", headers=buyer).status_code == 422
    assert client.patch(f"{ITEMS}/{first}", headers=buyer, json={"quantity": 1, "buyer_id": other_id}).status_code == 422
    assert add(client, buyer, "9223372036854775807").status_code == 404
    assert session.get(CartItem, (buyer_id, int(first))).quantity == 1


@pytest.fixture
def committed_cart(event_sessions, monkeypatch):
    def scoped_session():
        with event_sessions() as session:
            yield session

    monkeypatch.setitem(app.dependency_overrides, get_session, scoped_session)
    with event_sessions() as session:
        first, _, _ = products(session)
        session.get(Inventory, int(first)).quantity = 1
        session.commit()
    yield event_sessions, first


def test_concurrent_adds_preserve_stock_and_emit_one_event(committed_cart):
    sessions, first = committed_cart
    with TestClient(app) as client:
        buyer_id, buyer = register(client)
        _, other = register(client)
    barrier = Barrier(2, timeout=5)

    def submit(_):
        with TestClient(app) as client:
            barrier.wait()
            return add(client, buyer, first)

    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(submit, range(2)))
    assert sorted(reply.status_code for reply in replies) == [200, 409]
    assert next(reply for reply in replies if reply.status_code == 409).json()["code"] == "insufficient_stock"
    with sessions() as session:
        assert session.get(CartItem, (buyer_id, int(first))).quantity == 1
        assert session.get(Inventory, int(first)).quantity == 1
        assert session.scalar(select(func.count()).select_from(OutboxEvent)) == 1
    with TestClient(app) as client:
        cart_body(add(client, other, first))
    with sessions() as session:
        assert session.get(Inventory, int(first)).quantity == 1
        assert session.scalar(select(func.count()).select_from(OutboxEvent)) == 2


def test_cart_read_waits_for_an_inflight_add(committed_cart, monkeypatch):
    _, first = committed_cart
    append_entered, release_add, read_entered = Event(), Event(), Event()
    append, lock_buyer = service.append_event, cart_queries.lock_buyer_cart

    def pause_before_commit(*args):
        append(*args)
        append_entered.set()
        assert release_add.wait(5)

    def track_read(session, buyer_id, *, read=False):
        if read:
            read_entered.set()
        return lock_buyer(session, buyer_id, read=read)

    def read_cart(headers):
        with TestClient(app) as client:
            return client.get(CART, headers=headers)

    def write_cart(headers):
        with TestClient(app) as client:
            return add(client, headers, first)

    monkeypatch.setattr(service, "append_event", pause_before_commit)
    monkeypatch.setattr(cart_queries, "lock_buyer_cart", track_read)
    with TestClient(app) as client:
        _, headers = register(client)
    with ThreadPoolExecutor(max_workers=2) as pool:
        adding = pool.submit(write_cart, headers)
        try:
            assert append_entered.wait(5)
            reading = pool.submit(read_cart, headers)
            assert read_entered.wait(5)
            with pytest.raises(TimeoutError):
                reading.result(timeout=0.25)
        finally:
            release_add.set()
        assert cart_body(reading.result(timeout=5)) == cart_body(adding.result(timeout=5))


def test_cart_outbox_rollback_and_pending_event_delivery(committed_cart, broker, monkeypatch):
    sessions, first = committed_cart
    channel, publisher = broker
    original = service.append_event

    def fail_after_append(session, *args):
        original(session, *args)
        session.flush()
        raise RuntimeError("force rollback before commit")

    with TestClient(app) as client:
        buyer_id, buyer = register(client)
        with monkeypatch.context() as patch:
            patch.setattr(service, "append_event", fail_after_append)
            failed = add(client, buyer, first)
            assert failed.status_code == 500 and failed.headers["Cache-Control"] == "no-store"
        assert cart_body(client.get(CART, headers=buyer))["groups"] == []
        with sessions() as session:
            assert session.scalar(select(OutboxEvent)) is None
        cart_body(add(client, buyer, first))

    assert relay_once(sessions, publisher) == 0
    with sessions.begin() as session:
        event = session.scalars(select(OutboxEvent)).one()
        assert event.published_at is None and event.publish_attempts == 1
        event_id = event.event_id
        session.execute(update(OutboxEvent).values(next_publish_at=func.now()))
    declare_topology(channel, (HOMEPAGE_QUEUE,))
    try:
        assert relay_once(sessions, publisher) == 1
        method, _, payload = channel.basic_get(HOMEPAGE_QUEUE, auto_ack=True)
        assert method.routing_key == "cart.item_added"
        envelope = EventEnvelope.model_validate_json(payload)
        assert envelope.event_id == event_id and envelope.schema_version == 1
        assert envelope.payload == {"shopper_id": buyer_id, "product_id": int(first)}
        with sessions() as session:
            assert session.get(OutboxEvent, event_id).published_at is not None
    finally:
        channel.queue_delete(HOMEPAGE_QUEUE)
