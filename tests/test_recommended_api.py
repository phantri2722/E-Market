from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.main import app
from backend.commerce.catalog.models import Inventory, Product
from backend.discovery.homepage import routes
from backend.discovery.homepage.models import ShopperProfile
from backend.discovery.search.embeddings import MODEL_VERSION
from backend.discovery.search.models import SearchSubmission
from backend.messaging.outbox import OutboxEvent

from test_buyer_checkout import checkout_db, register
from test_interest_profiles import add_product_embedding, axis


def test_search_submission_attribution_and_replay(checkout_db):
    sessions, _ = checkout_db
    path = "/api/v1/search-submissions"
    with TestClient(app) as client:
        buyer, headers = register(client)
        _, other = register(client)
        body = {"query": "  boots  ", "submission_id": str(uuid4())}
        assert client.post(path, headers=headers, json=body).status_code == 204
        assert client.post(path, headers=headers, json=body | {"query": "boots"}).status_code == 204
        assert client.post(path, headers=other, json=body).status_code == 409
        assert client.post(path, json=body).status_code == 409
        assert client.post(path, headers=headers | {"Origin": "https://untrusted.example"}, json=body).status_code == 403
        assert client.post(path, headers={"Authorization": "Bearer bad"}, json=body).status_code == 401
        invalid = client.post(path, headers=headers, json={"query": "private words"})
        assert invalid.status_code == 422 and "private words" not in invalid.text
        assert client.post(path, json=body | {"submission_id": str(uuid4())}).status_code == 204
        spec = client.get("/openapi.json").json()["paths"]
        assert spec[path]["post"]["security"] == [{"BuyerAccessToken": []}, {}]
        assert spec["/api/v1/recommended"]["get"]["security"] == [{"BuyerAccessToken": []}]
    with sessions() as session:
        submissions = session.scalars(select(SearchSubmission).order_by(SearchSubmission.occurred_at)).all()
        assert [(row.query, row.shopper_id) for row in submissions] == [("boots", buyer), ("boots", None)]
        assert session.scalar(select(func.count()).select_from(OutboxEvent)) == 2


def test_recommended_is_buyer_scoped_and_checks_live_catalog(checkout_db, monkeypatch):
    sessions, (first, second) = checkout_db
    path = "/api/v1/recommended"
    with TestClient(app) as client:
        denied = client.get(path)
        assert denied.status_code == 401 and denied.headers["Cache-Control"] == "no-store"
        buyer_id, buyer = register(client)
        _, other = register(client)
        cold = client.get(path, headers=buyer).json()
        assert cold["mode"] == "catalog" and [item["id"] for item in cold["items"]] == [first, second]
        assert client.get(path, headers=buyer, params={"max_price_vnd": "40"}).json()["items"][0]["id"] == second
        for value in ("-1", "bad", "9223372036854775808"):
            assert client.get(path, headers=buyer, params={"max_price_vnd": value}).status_code == 422
        with sessions.begin() as session:
            add_product_embedding(session, second, axis(2))
            now = datetime.now(UTC)
            session.add(ShopperProfile(shopper_id=buyer_id, text_model_version=MODEL_VERSION, interest_embedding=axis(2).tolist(),
                                       valid_until=now + timedelta(days=1), calculated_at=now))
        personalized = client.get(path, headers=buyer, params={"limit": 1}).json()
        assert personalized["mode"] == "personalized"
        assert personalized["items"][0]["id"] == second and personalized["next_offset"] == 1
        assert client.get(path, headers=buyer, params={"offset": 1, "limit": 1}).json()["items"][0]["id"] == first
        assert client.get(path, headers=other).json() == cold
        with sessions.begin() as session:
            add_product_embedding(session, first, axis(2))
        tied = client.get(path, headers=buyer).json()
        assert [item["id"] for item in tied["items"]] == [first, second]
        with sessions.begin() as session:
            session.get(Product, int(first)).name = "This edit makes its vector stale"
            session.get(Product, int(second)).unit_price = 41
        assert client.get(path, headers=buyer).json()["items"][0]["id"] == second
        assert client.get(path, headers=buyer, params={"max_price_vnd": "40"}).json()["items"] == []
        with sessions.begin() as session:
            session.get(Inventory, int(second)).quantity = 0
            session.get(Product, int(first)).status = "withdrawn"
        assert client.get(path, headers=buyer).json()["items"] == []

        def fail(*_):
            raise ValueError("simulated private ranking failure")

        monkeypatch.setattr(routes, "list_recommended_products", fail)
        unavailable = client.get(path, headers=buyer)
        assert unavailable.status_code == 503 and unavailable.headers["Cache-Control"] == "no-store"
        assert "private" not in unavailable.text
