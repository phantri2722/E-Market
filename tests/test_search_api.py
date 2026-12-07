import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.database import get_session
from backend.app.main import app
from backend.commerce.catalog.models import Category, Product
from backend.discovery.search import index as index_module
from backend.discovery.search import main as search_service
from backend.discovery.search import routes as search_routes
from backend.discovery.search.bm25 import BM25Index
from backend.discovery.search.index import SearchIndex, rebuild_search_index


@pytest.fixture
def search(catalog, monkeypatch):
    public, session = catalog
    rebuild_search_index(session)
    session.commit()
    monkeypatch.setattr(search_service, "index", SearchIndex())
    monkeypatch.setitem(search_service.app.dependency_overrides, get_session, app.dependency_overrides[get_session])
    internal = TestClient(search_service.app)

    def forward(url, *, json, **_options):
        assert url.endswith("/internal/search")
        return internal.post("/internal/search", json=json)

    monkeypatch.setattr(httpx, "post", forward)
    try:
        yield public, session
    finally:
        internal.close()


def test_bm25_accent_normalization_eligibility_and_stable_ties():
    index = BM25Index([(3, "Café mug"), (1, "Cafe mug"), (2, "wireless headphones")])
    assert index.rank("CAFÉ", {1, 2, 3}) == [1, 3]
    assert index.rank("cafe", {2, 3}) == [3]
    assert index.rank("headphones", {1, 3}) == []


def test_seeded_search_applies_combined_filters_and_opens_product(search):
    client, session = search
    product = session.scalar(select(Product).where(Product.name.startswith("Samsung Galaxy Note 5 N920T")).limit(1))
    params = {
        "q": "Samsung Galaxy Note 5 N920T",
        "category": "dien-tu",
        "min_price_vnd": str(product.unit_price),
        "max_price_vnd": str(product.unit_price),
        "brand": product.brand.lower(),
        "province_code": "01",
    }
    response = client.get("/api/search", params=params)
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert str(product.id) in {item["id"] for item in response.json()["items"]}
    assert client.get(f"/api/products/{product.id}").status_code == 200
    response = client.get("/api/search", params={**params, "province_code": "79"})
    assert response.json() == {"items": [], "next_offset": None}
    response = client.get("/api/search", params={**params, "province_code": " 01"})
    assert response.json() == {"items": [], "next_offset": None}

    product.unit_price += 1
    session.commit()
    response = client.get("/api/search", params=params)
    assert str(product.id) not in {item["id"] for item in response.json()["items"]}


def test_one_character_search_and_paging(search):
    client, _ = search
    first = client.get("/api/search", params={"q": "a", "limit": 1}).json()
    assert len(first["items"]) == 1 and first["next_offset"] == 1
    second = client.get("/api/search", params={"q": "a", "limit": 1, "offset": 1}).json()
    assert len(second["items"]) == 1
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert client.get("/api/search?q=wireless&category=missing-category").status_code == 404
    assert client.get("/api/search?q=...").json() == {"items": [], "next_offset": None}


def test_product_withdrawn_after_ranking_is_not_returned(search, monkeypatch):
    client, session = search
    product = session.scalar(select(Product).where(Product.name.startswith("Samsung Galaxy Note 5 N920T")).limit(1))
    product_id = product.id
    rank = search_routes.request_ranking

    def withdraw_after_ranking(request):
        result = rank(request)
        assert product_id in result.product_ids
        product.status = "withdrawn"
        session.commit()
        return result

    monkeypatch.setattr(search_routes, "request_ranking", withdraw_after_ranking)
    response = client.get("/api/search?q=Samsung+Galaxy+Note+5+N920T")
    assert response.status_code == 200
    assert str(product_id) not in {item["id"] for item in response.json()["items"]}


@pytest.mark.parametrize("query", [
    "q=", "q=%20%20", "q=speaker%00", "q=speaker&min_price_vnd=2&max_price_vnd=1",
    "q=speaker&max_price_vnd=9223372036854775808", "q=speaker&offset=401",
])
def test_invalid_search_parameters(query):
    with TestClient(app) as client:
        response = client.get(f"/api/search?{query}")
        assert response.status_code == 422
        assert response.headers["Cache-Control"] == "no-store"


def test_search_service_failure_returns_generic_503(catalog, monkeypatch):
    client, _ = catalog

    def fail(*_args, **_kwargs):
        raise httpx.ConnectError("private connection details")

    monkeypatch.setattr(httpx, "post", fail)
    response = client.get("/api/search?q=phone")
    assert response.status_code == 503
    assert response.json() == {"detail": "Search temporarily unavailable"}
    assert response.headers["Cache-Control"] == "no-store"


def test_search_startup_reports_missing_database_url(monkeypatch, caplog):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(search_service, "index", SearchIndex())
    with TestClient(search_service.app) as client:
        assert client.get("/health").status_code == 200
        response = client.post("/internal/search", json={"q": "hat", "eligible_ids": [1]})
        assert response.status_code == 503
    assert "Set DATABASE_URL in the terminal that starts the search service." in caplog.text


def test_rebuild_refreshes_the_cached_index(catalog, monkeypatch):
    _, session = catalog
    category = session.scalar(select(Category).where(Category.slug == "dien-thoai-va-phu-kien"))
    product = session.scalar(select(Product).where(Product.category_id == category.id).limit(1))
    product_id = product.id
    rebuild_search_index(session)
    session.commit()
    clock = [0]
    monkeypatch.setattr(index_module, "monotonic", lambda: clock[0])
    index = SearchIndex()
    assert index.get(session).rank("zyzzyspecialtoken", {product_id}) == []

    product.name = "zyzzyspecialtoken"
    rebuild_search_index(session)
    session.commit()
    clock[0] = 2
    assert index.get(session).rank("zyzzyspecialtoken", {product_id}) == [product_id]
