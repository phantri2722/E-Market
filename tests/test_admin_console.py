from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.main import app
from backend.commerce.audit import AuditEvent
from backend.messaging.outbox import OutboxEvent

from marketplace_helpers import (  # noqa: F401
    STAFF_PASSWORD, checkout_db, login_all, market, register, sign_in,
)

ADMIN = "/api/v1/admin"


def test_category_create_rename_move_and_cycle_guard(market):
    with TestClient(app) as client:
        login_all(client, market)
        admin = market.headers["admin"]
        assert client.post(f"{ADMIN}/categories", headers=market.headers["seller"],
                           json={"name": "Shoes", "slug": "shoes"}).status_code == 403
        parent = client.post(f"{ADMIN}/categories", headers=admin, json={"name": "Shoes", "slug": "shoes"})
        assert parent.status_code == 201, parent.text
        parent = parent.json()
        child = client.post(f"{ADMIN}/categories", headers=admin,
                            json={"name": "Running", "slug": "running", "parent_id": parent["id"]}).json()
        taken = client.post(f"{ADMIN}/categories", headers=admin, json={"name": "Dup", "slug": "shoes"})
        assert taken.status_code == 409 and taken.json()["code"] == "slug_taken"
        unknown = client.post(f"{ADMIN}/categories", headers=admin,
                              json={"name": "X", "slug": "x", "parent_id": "999999"})
        assert unknown.status_code == 422 and unknown.json()["code"] == "unknown_parent"

        cycle = client.patch(f"{ADMIN}/categories/{parent['id']}", headers=admin, json={"parent_id": child["id"]})
        assert cycle.status_code == 409 and cycle.json()["code"] == "category_cycle"
        self_parent = client.patch(f"{ADMIN}/categories/{parent['id']}", headers=admin, json={"parent_id": parent["id"]})
        assert self_parent.json()["code"] == "category_cycle"

        renamed = client.patch(f"{ADMIN}/categories/{parent['id']}", headers=admin, json={"name": "Footwear"}).json()
        assert renamed["name"] == "Footwear" and renamed["version"] == 2
        moved = client.patch(f"{ADMIN}/categories/{child['id']}", headers=admin, json={"parent_id": None}).json()
        assert moved["parent_id"] is None
        tree = {item["slug"]: item for item in client.get("/api/v1/categories").json()["items"]}
        assert tree["shoes"]["name"] == "Footwear" and tree["running"]["parent_slug"] is None
        assert client.patch(f"{ADMIN}/categories/{child['id']}", headers=admin, json={}).status_code == 422
    with market.sessions() as session:
        keys = session.scalars(select(OutboxEvent.routing_key).where(OutboxEvent.routing_key.like("category.%"))
                               .order_by(OutboxEvent.occurred_at)).all()
        assert keys == ["category.created", "category.created", "category.renamed", "category.moved"]


def test_staff_accounts_and_shop_memberships(market):
    with TestClient(app) as client:
        login_all(client, market)
        admin = market.headers["admin"]
        body = {"email": "new.seller@example.com", "full_name": "New Seller", "role": "seller",
                "password": "a long seller password"}
        created = client.post(f"{ADMIN}/users", headers=admin, json=body)
        assert created.status_code == 201 and created.json()["role"] == "seller"
        assert client.post(f"{ADMIN}/users", headers=admin, json=body).status_code == 409
        assert client.post(f"{ADMIN}/users", headers=admin, json=body | {"role": "buyer"}).status_code == 422
        assert client.post(f"{ADMIN}/users", headers=admin, json=body | {"password": "short"}).status_code == 422
        seller_id = created.json()["id"]

        new_seller = sign_in(client, "new.seller@example.com", "a long seller password")
        me = client.get("/api/v1/users/me", headers=new_seller).json()
        assert me["role"] == "seller"
        assert client.get("/api/v1/users/me/shops", headers=new_seller).json()["items"] == []

        shop = client.post(f"{ADMIN}/shops", headers=admin,
                           json={"slug": "gamma", "name": "Gamma", "province_code": "HCM"}).json()
        path = f"{ADMIN}/shops/{shop['id']}/members/{seller_id}"
        assert client.put(path, headers=admin).status_code == 201
        assert client.put(path, headers=admin).status_code == 200
        _, buyer = register(client)
        buyer_id = client.get("/api/v1/users/me", headers=buyer).json()["id"]
        not_seller = client.put(f"{ADMIN}/shops/{shop['id']}/members/{buyer_id}", headers=admin)
        assert not_seller.status_code == 422 and not_seller.json()["code"] == "not_a_seller"
        members = client.get(f"{ADMIN}/shops/{shop['id']}/members", headers=admin).json()["items"]
        assert [member["user_id"] for member in members] == [seller_id]
        assert [s["slug"] for s in client.get("/api/v1/users/me/shops", headers=new_seller).json()["items"]] == ["gamma"]
        assert client.delete(path, headers=admin).status_code == 204
        assert client.get(f"/api/v1/shops/{shop['id']}/orders", headers=new_seller).status_code == 403

        sellers = client.get(f"{ADMIN}/users", headers=admin, params={"role": "seller", "limit": 2}).json()
        assert len(sellers["items"]) == 2 and sellers["next_before_user_id"] is not None
        shops = client.get(f"{ADMIN}/shops", headers=admin).json()["items"]
        assert {item["slug"]: item["product_count"] for item in shops}["alpha"] == 1
    with market.sessions() as session:
        actions = session.scalars(select(AuditEvent.action).order_by(AuditEvent.id)).all()
        assert actions == ["user.created", "shop.created", "shop.member_added", "shop.member_removed"]


def test_logout_and_password_change_apply_to_staff(market):
    with TestClient(app) as client:
        login_all(client, market)
        seller = market.headers["seller"]
        change = client.put("/api/v1/users/me/password", headers=seller,
                            json={"current_password": STAFF_PASSWORD, "new_password": "a brand new password"})
        assert change.status_code == 200 and change.json()["user"]["role"] == "seller"
        assert client.get("/api/v1/users/me/shops", headers=seller).status_code == 401
        renewed = market.headers["seller"] | {"Authorization": f"Bearer {change.json()['access_token']}"}
        assert client.get("/api/v1/users/me/shops", headers=renewed).status_code == 200
        assert client.delete("/api/v1/auth/sessions/current", headers=renewed).status_code == 204
        refreshed = client.post("/api/v1/auth/tokens", headers=renewed)
        assert refreshed.status_code == 401


def test_system_status_reports_outbox_and_metrics(market):
    with TestClient(app) as client:
        login_all(client, market)
        admin = market.headers["admin"]
        client.get("/api/v1/categories")
        status = client.get(f"{ADMIN}/system/status", headers=admin)
        assert status.status_code == 200
        body = status.json()
        assert body["database"] == "ok" and body["outbox"]["pending"] >= 0
        assert any(route["route"] == "GET /api/v1/categories" for route in body["routes"])
        assert client.get(f"{ADMIN}/system/status", headers=market.headers["seller"]).status_code == 403
        assert client.get(f"{ADMIN}/system/status").status_code == 401
