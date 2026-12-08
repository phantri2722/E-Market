"""API v2, v1 deprecation signals, request IDs, security headers, readiness, and the error contract."""

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.main import app
from backend.commerce.catalog.models import Product


def test_v2_catalog_cursor_paging_and_field_mask(catalog):
    client, session = catalog
    total = session.scalar(select(func.count()).where(Product.status == "active"))
    first = client.get("/api/v2/products", params={"limit": 2})
    assert first.status_code == 200 and "Deprecation" not in first.headers
    page = first.json()
    assert len(page["data"]) == 2 and page["page"]["limit"] == 2 and page["page"]["next_cursor"]
    product = page["data"][0]
    assert set(product) == {"id", "name", "brand", "category", "shop", "price", "availability",
                            "primary_image_url", "rating"}
    assert product["price"]["currency"] == "VND" and isinstance(product["price"]["amount"], int)
    assert product["availability"] in {"in_stock", "out_of_stock"}

    second = client.get("/api/v2/products", params={"limit": 2, "after": page["page"]["next_cursor"]}).json()
    assert int(second["data"][0]["id"]) > int(page["data"][-1]["id"])

    masked = client.get("/api/v2/products", params={"limit": 1, "fields": "name,price"}).json()["data"][0]
    assert set(masked) == {"id", "name", "price"}
    assert client.get("/api/v2/products", params={"fields": "name,secret"}).status_code == 400
    assert client.get("/api/v2/products", params={"after": "not-a-cursor"}).status_code == 400
    detail = client.get(f"/api/v2/products/{product['id']}", params={"fields": "rating"}).json()
    assert set(detail) == {"id", "rating"} and set(detail["rating"]) == {"average", "count"}
    assert client.get("/api/v2/products/999999999").status_code == 404
    assert total > 2


def test_v1_catalog_reads_announce_deprecation(catalog):
    client, _ = catalog
    response = client.get("/api/v1/products", params={"limit": 1})
    assert response.status_code == 200
    assert response.headers["Deprecation"].startswith("@")
    assert response.headers["Sunset"].endswith("GMT")
    assert 'rel="successor-version"' in response.headers["Link"]
    spec = client.get("/openapi.json").json()
    assert spec["paths"]["/api/v1/products"]["get"]["deprecated"] is True
    assert spec["info"]["version"] and "/api/v2/products" in spec["paths"]


def test_request_id_security_headers_and_readiness(catalog):
    client, _ = catalog
    response = client.get("/api/v1/categories", headers={"X-Request-ID": "trace-12345678"})
    assert response.headers["X-Request-ID"] == "trace-12345678"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    generated = client.get("/api/v1/health", headers={"X-Request-ID": "bad id\n"})
    assert len(generated.headers["X-Request-ID"]) == 32
    assert "Content-Security-Policy" not in client.get("/docs").headers
    ready = client.get("/api/v1/health/ready")
    assert ready.status_code == 200 and ready.json()["status"] == "ready"


def test_readiness_reports_missing_database(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(app) as client:
        response = client.get("/api/v1/health/ready")
    assert response.status_code == 503 and "detail" in response.json()


def test_unknown_and_unauthorized_routes_use_json_errors(catalog):
    client, _ = catalog
    for path, status in (("/api/v1/admin/categories", 401), ("/api/v1/users/me/shops", 401),
                         ("/api/v1/no-such-thing", 404), ("/api/v1/products/0", 422)):
        response = client.get(path)
        assert response.status_code == status and "detail" in response.json()
