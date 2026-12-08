from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.main import app
from backend.commerce.audit import AuditEvent
from backend.commerce.catalog.models import Inventory, Product
from backend.commerce.orders.models import ShopOrder
from backend.messaging.outbox import OutboxEvent

from marketplace_helpers import checkout_db, login_all, market, pay, register, reviewed_cart  # noqa: F401

LISTING = {
    "name": "Trail running shoes", "brand": "Acme", "description": "Grippy outsole for rocky trails.",
    "category_slug": "accessories", "unit_price_vnd": "890000", "stock_quantity": 3,
    "image_urls": ["https://example.com/shoes.jpg"],
}


def test_seller_sees_only_own_shops_and_orders(market):
    with TestClient(app) as client:
        login_all(client, market)
        seller, other = market.headers["seller"], market.headers["other_seller"]
        _, buyer = register(client)
        receipt = pay(client, buyer, reviewed_cart(client, buyer, market.products)).json()
        alpha_order, beta_order = [order["shop_order_id"] for order in receipt["orders"]]

        shops = client.get("/api/v1/users/me/shops", headers=seller).json()["items"]
        assert [shop["id"] for shop in shops] == [str(market.shops[0])]
        page = client.get(f"/api/v1/shops/{market.shops[0]}/orders", headers=seller).json()
        assert [order["order_id"] for order in page["items"]] == [alpha_order]
        assert page["items"][0]["total_vnd"] == "60" and page["items"][0]["buyer_name"] == "Checkout Buyer"
        assert client.get(f"/api/v1/shops/{market.shops[0]}/orders", headers=seller,
                          params={"status": "shipping"}).json()["items"] == []

        # Cross-shop access is forbidden; another shop's order is not found in this shop.
        assert client.get(f"/api/v1/shops/{market.shops[1]}/orders", headers=seller).status_code == 403
        assert client.get(f"/api/v1/shops/{market.shops[0]}/orders/{beta_order}", headers=seller).status_code == 404
        assert client.post(f"/api/v1/shops/{market.shops[0]}/orders/{alpha_order}/dispatch",
                           headers=other).status_code == 403
        # Buyers and admins cannot use the seller center.
        assert client.get("/api/v1/users/me/shops", headers=buyer).status_code == 403
        assert client.get("/api/v1/users/me/shops", headers=market.headers["admin"]).status_code == 403
        assert client.get("/api/v1/users/me/shops").status_code == 401
        assert client.get("/api/v1/shops/999999/orders", headers=seller).status_code == 404


def test_dispatch_and_delivery_lifecycle(market):
    with TestClient(app) as client:
        login_all(client, market)
        seller = market.headers["seller"]
        _, buyer = register(client)
        receipt = pay(client, buyer, reviewed_cart(client, buyer, market.products)).json()
        order_id, sibling = [order["shop_order_id"] for order in receipt["orders"]]
        base = f"/api/v1/shops/{market.shops[0]}/orders/{order_id}"

        early = client.post(f"{base}/deliver", headers=seller)
        assert early.status_code == 409 and early.json()["code"] == "order_not_shipping"
        dispatched = client.post(f"{base}/dispatch", headers=seller)
        assert dispatched.status_code == 200 and dispatched.json()["status"] == "shipping"
        assert client.post(f"{base}/dispatch", headers=seller).json() == dispatched.json()  # idempotent retry
        # Dispatch ends the buyer's cancellation window.
        refused = client.post(f"/api/v1/orders/{order_id}/cancel", headers=buyer)
        assert refused.status_code == 409 and refused.json()["code"] == "order_not_cancellable"
        assert client.get(f"/api/v1/orders/{order_id}", headers=buyer).json()["status"] == "shipping"

        delivered = client.post(f"{base}/deliver", headers=seller).json()
        assert delivered["status"] == "completed" and delivered["delivered_at"] >= delivered["dispatched_at"]
        assert client.get(f"/api/v1/orders/{order_id}", headers=buyer).json()["status"] == "completed"
        assert client.get(f"/api/v1/orders/{sibling}", headers=buyer).json()["status"] == "paid"

        cancelled = client.post(f"/api/v1/orders/{sibling}/cancel", headers=buyer)
        assert cancelled.status_code == 200
        beta = f"/api/v1/shops/{market.shops[1]}/orders/{sibling}/dispatch"
        blocked = client.post(beta, headers=market.headers["other_seller"])
        assert blocked.status_code == 409 and blocked.json()["code"] == "order_not_dispatchable"
    with market.sessions() as session:
        actions = session.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all()
        assert actions == ["order.dispatched", "order.delivered"]


def test_dispatch_and_cancellation_race_has_one_winner(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        receipt = pay(client, buyer, reviewed_cart(client, buyer, market.products[:1])).json()
    order_id = receipt["orders"][0]["shop_order_id"]
    barrier = Barrier(2, timeout=5)

    def act(kind):
        with TestClient(app) as client:
            barrier.wait()
            if kind == "dispatch":
                return client.post(f"/api/v1/shops/{market.shops[0]}/orders/{order_id}/dispatch",
                                   headers=market.headers["seller"])
            return client.post(f"/api/v1/orders/{order_id}/cancel", headers=buyer)

    with ThreadPoolExecutor(max_workers=2) as pool:
        dispatch, cancel = pool.map(act, ("dispatch", "cancel"))
    assert sorted([dispatch.status_code, cancel.status_code]) == [200, 409]
    with market.sessions() as session:
        order = session.get(ShopOrder, int(order_id))
        stock = session.get(Inventory, int(market.products[0])).quantity
        if dispatch.status_code == 200:
            assert order.status == "shipping" and stock == 1
        else:
            assert order.status == "cancelled" and stock == 2


def test_listing_management_versions_and_events(market):
    shop = market.shops[0]
    with TestClient(app) as client:
        login_all(client, market)
        seller = market.headers["seller"]
        created = client.post(f"/api/v1/shops/{shop}/products", headers=seller, json=LISTING)
        assert created.status_code == 201, created.text
        product = created.json()
        assert created.headers["ETag"] == '"1"' and created.headers["Location"].endswith(f"/products/{product['id']}")
        assert product["status"] == "active" and product["stock_quantity"] == 3 and product["version"] == 1
        assert client.get(f"/api/v1/products/{product['id']}").json()["unit_price_vnd"] == "890000"

        path = f"/api/v1/shops/{shop}/products/{product['id']}"
        patched = client.patch(path, headers=seller | {"If-Match": '"1"'},
                               json={"unit_price_vnd": "790000", "brand": None})
        assert patched.status_code == 200 and patched.headers["ETag"] == '"2"'
        assert patched.json()["brand"] is None and patched.json()["name"] == LISTING["name"]
        stale = client.patch(path, headers=seller | {"If-Match": '"1"'}, json={"stock_quantity": 0})
        assert stale.status_code == 412 and stale.json()["code"] == "version_mismatch"

        for body in ({"stock_quantity": -1}, {"name": None}, {}, {"unit_price_vnd": "0"}, {"shop_id": "1"}):
            assert client.patch(path, headers=seller, json=body).status_code == 422
        unknown = client.patch(path, headers=seller, json={"category_slug": "no-such-category"})
        assert unknown.status_code == 422 and unknown.json()["code"] == "unknown_category"
        assert client.patch(path, headers=market.headers["other_seller"], json={"stock_quantity": 9}).status_code == 403

        withdrawn = client.post(f"{path}/withdraw", headers=seller)
        assert withdrawn.json()["status"] == "withdrawn"
        assert client.post(f"{path}/withdraw", headers=seller).json()["version"] == withdrawn.json()["version"]
        assert client.get(f"/api/v1/products/{product['id']}").status_code == 404
        _, buyer = register(client)
        add = client.post("/api/v1/cart/items", headers=buyer, json={"product_id": product["id"], "quantity": 1})
        assert add.status_code == 409

        listed = client.get(f"/api/v1/shops/{shop}/products", headers=seller, params={"status": "withdrawn"}).json()
        assert [item["id"] for item in listed["items"]] == [product["id"]]
        assert client.post(f"/api/v1/shops/{shop}/products", headers=market.headers["admin"],
                           json=LISTING).status_code == 403
        assert client.post(f"/api/v1/shops/{shop}/products", headers={"Authorization":
                           seller["Authorization"]}, json=LISTING).status_code == 403  # missing Origin
    with market.sessions() as session:
        events = session.execute(select(OutboxEvent.routing_key, OutboxEvent.payload)
                                 .where(OutboxEvent.routing_key.like("listing.%")).order_by(OutboxEvent.occurred_at,
                                                                                            OutboxEvent.routing_key)).all()
        assert [(key, payload["source_version"]) for key, payload in events] == [
            ("listing.created", 1), ("listing.updated", 2), ("listing.withdrawn", 3)]
        assert session.get(Product, int(product["id"])).version == 3


def test_stock_change_to_zero_blocks_checkout(market):
    shop = market.shops[0]
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        body = reviewed_cart(client, buyer, market.products[:1])
        path = f"/api/v1/shops/{shop}/products/{market.products[0]}"
        assert client.patch(path, headers=market.headers["seller"], json={"stock_quantity": 0}).status_code == 200
        result = pay(client, buyer, body)
        assert result.status_code == 409 and result.json()["code"] == "items_unavailable"
