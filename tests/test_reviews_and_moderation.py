from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.main import app
from backend.commerce.catalog.models import Product
from backend.commerce.reviews.models import Review
from backend.messaging.outbox import OutboxEvent

from marketplace_helpers import (  # noqa: F401
    checkout_db, completed_purchase, login_all, market, pay, register, reviewed_cart,
)

REVIEWS = "/api/v1/reviews"


def review_body(receipt, index=0, rating=5, body="Great hat"):
    order = receipt["orders"][index]
    return {"order_id": order["shop_order_id"], "product_id": order["items"][0]["product_id"],
            "rating": rating, "body": body}


def test_verified_review_lifecycle_and_rating(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        _, other = register(client)
        receipt = completed_purchase(client, market, buyer)
        product_id = receipt["orders"][0]["items"][0]["product_id"]

        # The second shop's order is still paid: not reviewable yet.
        early = client.post(REVIEWS, headers=buyer, json=review_body(receipt, index=1))
        assert early.status_code == 409 and early.json()["code"] == "review_not_allowed"
        # Another buyer cannot review an order they did not place.
        assert client.post(REVIEWS, headers=other, json=review_body(receipt)).status_code == 404

        created = client.post(REVIEWS, headers=buyer, json=review_body(receipt, rating=3))
        assert created.status_code == 201, created.text
        review = created.json()
        assert created.headers["Location"] == f"{REVIEWS}/{review['id']}"
        duplicate = client.post(REVIEWS, headers=buyer, json=review_body(receipt))
        assert duplicate.status_code == 409 and duplicate.json()["code"] == "review_exists"

        page = client.get(f"/api/v1/products/{product_id}/reviews").json()
        assert page["summary"] == {"average": "3.00", "count": 1,
                                   "distribution": {"1": 0, "2": 0, "3": 1, "4": 0, "5": 0}}
        assert page["items"][0]["author_name"] == "Checkout B." and page["items"][0]["edited"] is False
        detail = client.get(f"/api/v1/products/{product_id}").json()
        assert detail["rating_average"] == "3.00" and detail["rating_count"] == 1

        edited = client.patch(f"{REVIEWS}/{review['id']}", headers=buyer, json={"rating": 5})
        assert edited.status_code == 200 and edited.json()["body"] == "Great hat"
        assert client.patch(f"{REVIEWS}/{review['id']}", headers=other, json={"rating": 1}).status_code == 404
        assert client.patch(f"{REVIEWS}/{review['id']}", headers=buyer, json={}).status_code == 422
        assert client.get(f"/api/v1/products/{product_id}/reviews").json()["summary"]["average"] == "5.00"

        # Rating filter: the product qualifies at 5 and an unrated product never qualifies.
        mine = client.get(f"/api/v1/orders/{receipt['orders'][0]['shop_order_id']}/reviews", headers=buyer).json()
        assert [item["status"] for item in mine["items"]] == ["published"]

        assert client.delete(f"{REVIEWS}/{review['id']}", headers=buyer).status_code == 204
        assert client.delete(f"{REVIEWS}/{review['id']}", headers=buyer).status_code == 204
        removed = client.get(f"/api/v1/products/{product_id}/reviews").json()
        assert removed["summary"]["count"] == 0 and removed["summary"]["average"] is None
        again = client.post(REVIEWS, headers=buyer, json=review_body(receipt))
        assert again.status_code == 409 and again.json()["code"] == "review_exists"
        assert client.patch(f"{REVIEWS}/{review['id']}", headers=buyer, json={"rating": 2}).json()["code"] == "review_removed"


def test_concurrent_submissions_create_one_review(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        receipt = completed_purchase(client, market, buyer)
    barrier = Barrier(2, timeout=5)

    def submit(_):
        with TestClient(app) as client:
            barrier.wait()
            return client.post(REVIEWS, headers=buyer, json=review_body(receipt))

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = sorted(reply.status_code for reply in pool.map(submit, range(2)))
    assert statuses == [201, 409]
    with market.sessions() as session:
        assert session.scalar(select(func.count()).select_from(Review)) == 1


def test_admin_moderates_reported_review(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, first = register(client)
        _, second = register(client)
        _, reporter = register(client)
        product_id = None
        ids = []
        for buyer, rating in ((first, 3), (second, 5)):
            receipt = completed_purchase(client, market, buyer)
            product_id = receipt["orders"][0]["items"][0]["product_id"]
            ids.append(client.post(REVIEWS, headers=buyer, json=review_body(receipt, rating=rating)).json()["id"])
        assert client.get(f"/api/v1/products/{product_id}/reviews").json()["summary"]["average"] == "4.00"

        own = client.post(f"{REVIEWS}/{ids[0]}/reports", headers=first, json={"reason": "spam"})
        assert own.status_code == 409 and own.json()["code"] == "own_review"
        report = client.post(f"{REVIEWS}/{ids[0]}/reports", headers=reporter, json={"reason": "offensive"})
        assert report.status_code == 201 and report.json()["status"] == "open"
        assert client.post(f"{REVIEWS}/{ids[0]}/reports", headers=reporter,
                           json={"reason": "offensive"}).json()["code"] == "already_reported"
        assert client.post(f"{REVIEWS}/{ids[0]}/reports", headers=reporter, json={"reason": "rude"}).status_code == 422

        admin = market.headers["admin"]
        assert client.get("/api/v1/admin/review-reports", headers=reporter).status_code == 403
        assert client.get("/api/v1/admin/review-reports", headers=market.headers["seller"]).status_code == 403
        queue = client.get("/api/v1/admin/review-reports", headers=admin).json()["items"]
        assert [item["review"]["id"] for item in queue] == [ids[0]] and queue[0]["review"]["product_name"] == "Hat"
        report_id = queue[0]["id"]
        removed = client.post(f"/api/v1/admin/review-reports/{report_id}/resolve", headers=admin,
                              json={"decision": "remove"})
        assert removed.status_code == 200 and removed.json()["status"] == "removed"
        assert removed.json()["review"]["status"] == "removed_by_admin"
        assert client.post(f"/api/v1/admin/review-reports/{report_id}/resolve", headers=admin,
                           json={"decision": "remove"}).status_code == 200
        conflicting = client.post(f"/api/v1/admin/review-reports/{report_id}/resolve", headers=admin,
                                  json={"decision": "retain"})
        assert conflicting.json()["code"] == "report_already_resolved"
        summary = client.get(f"/api/v1/products/{product_id}/reviews").json()
        assert summary["summary"]["average"] == "5.00" and [item["id"] for item in summary["items"]] == [ids[1]]


def test_admin_withdraws_reported_listing_and_seller_cannot_republish(market):
    with TestClient(app) as client:
        login_all(client, market)
        _, reporter = register(client)
        _, buyer = register(client)
        previous = completed_purchase(client, market, buyer)
        product_id = market.products[0]
        report = client.post(f"/api/v1/products/{product_id}/reports", headers=reporter,
                             json={"reason": "counterfeit", "details": "Logo looks fake"})
        assert report.status_code == 201
        admin = market.headers["admin"]
        report_id = client.get("/api/v1/admin/product-reports", headers=admin).json()["items"][0]["id"]
        result = client.post(f"/api/v1/admin/product-reports/{report_id}/resolve", headers=admin,
                             json={"decision": "withdraw"}).json()
        assert result["status"] == "withdrawn" and result["product"]["status"] == "withdrawn"
        assert client.get(f"/api/v1/products/{product_id}").status_code == 404
        assert client.post(f"/api/v1/products/{product_id}/reports", headers=buyer,
                           json={"reason": "other"}).status_code == 404

        path = f"/api/v1/shops/{market.shops[0]}/products/{product_id}"
        held = client.patch(path, headers=market.headers["seller"], json={"status": "active"})
        assert held.status_code == 409 and held.json()["code"] == "listing_under_moderation"
        # Past orders keep their purchased details.
        order = client.get(f"/api/v1/orders/{previous['orders'][0]['shop_order_id']}", headers=buyer).json()
        assert order["items"][0]["purchased_name"] == "Hat"

        assert client.post(f"/api/v1/admin/products/{product_id}/lift-moderation", headers=admin).status_code == 204
        assert client.patch(path, headers=market.headers["seller"], json={"status": "active"}).status_code == 200
        assert client.get(f"/api/v1/products/{product_id}").status_code == 200
    with market.sessions() as session:
        keys = session.scalars(select(OutboxEvent.routing_key).where(OutboxEvent.routing_key.like("listing.%"))
                               .order_by(OutboxEvent.occurred_at)).all()
        assert keys == ["listing.withdrawn", "listing.updated"]
        assert session.get(Product, int(product_id)).moderated_at is None


def test_search_rating_filter_excludes_unrated(market):
    from backend.commerce.catalog.queries import SearchFilters, search_candidate_ids

    with TestClient(app) as client:
        login_all(client, market)
        _, buyer = register(client)
        receipt = completed_purchase(client, market, buyer)
        client.post(REVIEWS, headers=buyer, json=review_body(receipt, rating=4))
    with market.sessions() as session:
        assert search_candidate_ids(session, SearchFilters(min_rating=4)) == [int(market.products[0])]
        assert search_candidate_ids(session, SearchFilters(min_rating=5)) == []
        assert len(search_candidate_ids(session, SearchFilters())) == 2
