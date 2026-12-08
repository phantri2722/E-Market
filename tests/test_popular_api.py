from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.main import app
from backend.commerce.accounts.models import User
from backend.commerce.catalog.models import Inventory, Product
from backend.discovery.homepage import activity
from backend.discovery.homepage.models import DailyProductPopularity, ProductPopularityRank, ProductPopularityRanking
from backend.discovery.homepage.ranking import prune_rankings, publish_ranking
from backend.messaging.outbox import OutboxEvent

from test_buyer_checkout import ORIGIN, checkout_db, register

NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)


def _rank(session, when):
    result = publish_ranking(session, when)
    assert result is not None
    return result[0]


def test_ranking_window_rounding_and_atomic_publication(checkout_db):
    sessions, (first, second) = checkout_db
    today = NOW.date()
    with sessions.begin() as session:
        session.add_all([
            DailyProductPopularity(product_id=int(first), utc_day=today, unique_viewers=20, unique_cart_adders=2,
                                   valid_paid_orders=1),
            DailyProductPopularity(product_id=int(second), utc_day=today - timedelta(days=29), unique_viewers=1),
            DailyProductPopularity(product_id=int(second), utc_day=today - timedelta(days=30), unique_viewers=100),
        ])
        original = _rank(session, NOW)
        assert session.get(ProductPopularityRank, (original, int(first))).score == Decimal(36)
        assert 0 < session.get(ProductPopularityRank, (original, int(second))).score < 1
        assert publish_ranking(session, NOW + timedelta(minutes=4)) is None
    with pytest.raises(RuntimeError), sessions.begin() as session:
        _rank(session, NOW + timedelta(days=7))
        raise RuntimeError("simulate interrupted publication")
    with sessions.begin() as session:
        assert session.scalars(select(ProductPopularityRanking.id)).all() == [original]
        seven_days = _rank(session, NOW + timedelta(days=7))
        assert session.get(ProductPopularityRank, (seven_days, int(first))).score == Decimal(18)
        assert session.get(ProductPopularityRank, (seven_days, int(second))) is None
        thirty_days = _rank(session, NOW + timedelta(days=30))
        assert session.get(ProductPopularityRank, (thirty_days, int(first))) is None
        prune_rankings(session, NOW + timedelta(days=30))
        assert session.scalars(select(ProductPopularityRanking.id)).all() == [thirty_days]


def test_two_publishers_share_one_generation(checkout_db):
    sessions, (first, _) = checkout_db
    with sessions.begin() as session:
        session.add(DailyProductPopularity(product_id=int(first), utc_day=NOW.date(), unique_viewers=1))
    barrier = Barrier(2, timeout=5)

    def publish(_):
        with sessions.begin() as session:
            barrier.wait()
            return publish_ranking(session, NOW)

    with ThreadPoolExecutor(max_workers=2) as threads:
        results = list(threads.map(publish, range(2)))
    assert sum(result is None for result in results) == 1
    with sessions() as session:
        rank, = session.scalars(select(ProductPopularityRank)).all()
        assert rank.position == 1 and rank.product_id == int(first)


def test_public_popular_paginates_catalog_and_pins_a_refresh(checkout_db):
    sessions, (first, second) = checkout_db
    with TestClient(app) as client:
        cold = client.get("/api/v1/popular", params={"limit": 1})
        assert cold.status_code == 200 and cold.headers["Cache-Control"] == "no-store"
        assert cold.json()["ranking_at"] is None and cold.json()["items"][0]["id"] == first
        with sessions.begin() as session:
            # Only the second product is scored in the first generation.
            activity_b = DailyProductPopularity(product_id=int(second), utc_day=NOW.date(), unique_viewers=2)
            session.add(activity_b)
            original = _rank(session, NOW)
        initial = client.get("/api/v1/popular", params={"limit": 1}).json()
        assert initial["items"][0]["id"] == second
        with sessions.begin() as session:
            # Tied scores now rank by ascending ID.
            session.add(DailyProductPopularity(product_id=int(first), utc_day=NOW.date(), unique_viewers=2))
        assert client.get("/api/v1/popular").json()["items"][0]["id"] == second
        with sessions.begin() as session:
            _rank(session, NOW + timedelta(minutes=5))
            session.get(Product, int(first)).unit_price = 150
        for cursor in (cold.json()["next_cursor"], initial["next_cursor"]):
            result = client.get("/api/v1/popular", params={"limit": 1, "cursor": cursor}).json()
            target = second if cursor == cold.json()["next_cursor"] else first
            assert result["items"][0]["id"] == target and result["next_cursor"] is None
        updated = client.get("/api/v1/popular").json()
        assert [item["id"] for item in updated["items"]] == [first, second]
        assert updated["items"][0]["unit_price_vnd"] == "150"
        with sessions.begin() as session:
            session.get(Product, int(first)).status = "withdrawn"
            session.get(Inventory, int(second)).quantity = 0
        assert client.get("/api/v1/popular").json()["items"] == []
        with sessions.begin() as session:
            session.delete(session.get(Inventory, int(second)))
            assert session.get(ProductPopularityRanking, original) is not None
            prune_rankings(session, NOW + timedelta(hours=2))
        expired = client.get("/api/v1/popular", params={"cursor": initial["next_cursor"]})
        assert expired.status_code == 409 and expired.json()["code"] == "ranking_expired"
        assert client.get("/api/v1/popular").json()["items"] == []
        for query in ({"limit": 0}, {"limit": 51}, {"cursor": "not-a-cursor"}, {"cursor": "!"}):
            assert client.get("/api/v1/popular", params=query).status_code == 422


def test_view_ingestion_sessions_origin_and_limits(checkout_db, monkeypatch):
    sessions, (first, second) = checkout_db
    monkeypatch.setattr(activity, "_guest_limits", {})
    monkeypatch.setenv("EMARKET_SECURE_COOKIES", "false")
    url = f"/api/v1/products/{first}/views"
    with TestClient(app) as guest, TestClient(app) as signed:
        assert guest.post(url).status_code == 403
        response = guest.post(url, headers=ORIGIN)
        assert response.status_code == 204 and "HttpOnly" in response.headers["Set-Cookie"]
        assert response.headers["Cache-Control"] == "no-store"
        assert guest.post(url, headers=ORIGIN).status_code == 204
        assert guest.post(url, headers=ORIGIN | {"Authorization": "Basic invalid"}).status_code == 401
        assert guest.post(url, headers=ORIGIN | {"Authorization": "Bearer invalid"}).status_code == 401
        buyer_id, buyer = register(signed)
        assert signed.post(url, headers=buyer).status_code == 204
        with sessions.begin() as session:
            session.get(User, buyer_id).role = "seller"
            session.get(Inventory, int(second)).quantity = 0
        assert signed.post(url, headers=buyer).status_code == 403
        assert guest.post(f"/api/v1/products/{second}/views", headers=ORIGIN).status_code == 204
        assert guest.post("/api/v1/products/9223372036854775807/views", headers=ORIGIN).status_code == 404
        assert guest.post("/api/v1/products/01/views", headers=ORIGIN).status_code == 422
        with sessions() as session:
            events = session.scalars(select(OutboxEvent).where(OutboxEvent.routing_key == "product.viewed")
                                     .order_by(OutboxEvent.occurred_at)).all()
            assert len(events) == 4 and all(event.occurred_at.tzinfo for event in events)
            guest_id = events[0].payload["guest_session_id"]
            assert events[1].payload == {"product_id": int(first), "guest_session_id": guest_id}
            assert events[2].payload == {"product_id": int(first), "shopper_id": buyer_id}
        monkeypatch.setattr(activity, "_guest_limits", {})
        for _ in range(30):
            assert guest.post(url, headers=ORIGIN).status_code == 204
        limited = guest.post(url, headers=ORIGIN)
        assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0
        monkeypatch.setattr(activity, "_guest_limits", {})
        for _ in range(60):
            guest.cookies.clear()
            assert guest.post(url, headers=ORIGIN | {"Cookie": f"{activity.GUEST_COOKIE}=tampered"}).status_code == 204
        assert guest.post(url, headers=ORIGIN).status_code == 429
        spec = client_openapi(guest)
        assert spec["/api/v1/products/{product_id}/views"]["post"]["security"] == [{"BuyerAccessToken": []}, {}]
        assert spec["/api/v1/popular"]["get"]["operationId"] == "listPopularProducts"


def client_openapi(client):
    return client.get("/openapi.json").json()["paths"]


@pytest.mark.parametrize("path,method,extra", [("/api/v1/popular", "GET", {}),
    ("/api/v1/products/1/views", "POST", ORIGIN | {"Cookie": f"{activity.GUEST_COOKIE}=invalid"})])
def test_popular_database_unavailable(path, method, extra, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("EMARKET_JWT_SIGNING_KEY", "isolated-view-test-secret-" * 3)
    monkeypatch.setattr(activity, "_guest_limits", {})
    with TestClient(app) as client:
        result = client.request(method, path, headers=extra)
        assert result.status_code == 503 and result.headers["Cache-Control"] == "no-store"
