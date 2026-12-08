"""Fixtures for seller, admin, review, and assistant tests on an isolated, migrated schema."""

from dataclasses import dataclass, field
from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.app import rate_limit
from backend.commerce.accounts.authentication import hash_password
from backend.commerce.accounts.models import User
from backend.commerce.catalog.models import Product, Shop, ShopMember

from test_buyer_checkout import ORIGIN, checkout_db, pay, register, reviewed_cart  # noqa: F401

STAFF_PASSWORD = "staff password 123"


@dataclass
class Market:
    sessions: object
    products: list[str]
    shops: list[int]
    headers: dict[str, dict[str, str]] = field(default_factory=dict)


def staff(sessions, role: str, shop_id: int | None = None) -> str:
    email = f"{role}-{uuid4().hex[:10]}@example.com"
    with sessions.begin() as session:
        user = User(email=email, full_name=f"Test {role.title()}", role=role, password_hash=hash_password(STAFF_PASSWORD))
        session.add(user)
        session.flush()
        if shop_id is not None:
            session.add(ShopMember(shop_id=shop_id, user_id=user.id))
    return email


def sign_in(client, email: str, password: str = STAFF_PASSWORD) -> dict[str, str]:
    response = client.post("/api/v1/auth/sessions", headers=ORIGIN, json={"email": email, "password": password})
    assert response.status_code == 201, response.text
    return ORIGIN | {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def market(checkout_db, monkeypatch):  # noqa: F811 - reuse the checkout fixture
    monkeypatch.setattr(rate_limit, "_windows", {})
    sessions, products = checkout_db
    with sessions() as session:
        shops = [session.scalar(select(Product.shop_id).where(Product.id == int(product_id)))
                 for product_id in products]
        assert all(session.get(Shop, shop_id) for shop_id in shops)
    accounts = {
        "seller": staff(sessions, "seller", shops[0]),
        "other_seller": staff(sessions, "seller", shops[1]),
        "admin": staff(sessions, "admin"),
    }
    market = Market(sessions, products, shops)
    market.emails = accounts
    return market


def login_all(client, market: Market) -> Market:
    for name, email in market.emails.items():
        market.headers[name] = sign_in(client, email)
    return market


def completed_purchase(client, market: Market, buyer: dict[str, str]) -> dict:
    """Buy both products, then dispatch and deliver the first shop's order as its seller."""
    receipt = pay(client, buyer, reviewed_cart(client, buyer, market.products))
    assert receipt.status_code == 201, receipt.text
    receipt = receipt.json()
    order_id = receipt["orders"][0]["shop_order_id"]
    base = f"/api/v1/shops/{market.shops[0]}/orders/{order_id}"
    assert client.post(f"{base}/dispatch", headers=market.headers["seller"]).status_code == 200
    assert client.post(f"{base}/deliver", headers=market.headers["seller"]).status_code == 200
    return receipt
