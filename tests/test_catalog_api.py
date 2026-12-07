import os

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from backend.app.database import get_session, get_session_factory
from backend.app.main import app
from backend.commerce.catalog.models import Category, Inventory, Product, ProductImage, Shop


@pytest.fixture
def catalog():
    test_url = os.environ.get("TEST_DATABASE_URL")
    if not test_url:
        pytest.skip("Set TEST_DATABASE_URL to a seeded PostgreSQL test database.")
    database = make_url(test_url).database
    local_database = make_url(os.environ["DATABASE_URL"]).database if "DATABASE_URL" in os.environ else "emarket"
    if not database or not database.endswith("_test") or database == local_database:
        pytest.fail("TEST_DATABASE_URL must point to a separate database ending in _test.")

    engine = get_session_factory(test_url).kw["bind"]
    with engine.connect() as connection, connection.begin() as transaction:
        def test_session():
            with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
                yield session

        app.dependency_overrides[get_session] = test_session
        try:
            with TestClient(app) as client, Session(
                bind=connection, join_transaction_mode="create_savepoint"
            ) as session:
                yield client, session
        finally:
            app.dependency_overrides.pop(get_session)
            transaction.rollback()


def test_seeded_categories_and_parent_browsing(catalog):
    client, _ = catalog
    response = client.get("/api/categories")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    categories = response.json()["items"]
    assert sum(category["parent_slug"] is None for category in categories) == 4
    assert sum(category["parent_slug"] is not None for category in categories) == 12
    assert {category["name"] for category in categories if category["parent_slug"] is None} == {
        "Electronics", "Fashion", "Home & Living", "Books & Stationery",
    }

    children = {item["slug"] for item in categories if item["parent_slug"] == "dien-tu"}
    assert len(children) == 3
    parent_page = client.get("/api/products", params={"category": "dien-tu"}).json()
    assert len(parent_page["items"]) == 24
    assert {item["category_slug"] for item in parent_page["items"]} <= children
    assert {item["shop"]["name"] for item in parent_page["items"]} == {"Demo Electronics Shop"}
    leaf = client.get("/api/products", params={"category": "dien-thoai-va-phu-kien"}).json()
    assert {item["category_slug"] for item in leaf["items"]} == {"dien-thoai-va-phu-kien"}


def test_seeded_product_text_is_localized(catalog):
    client, session = catalog
    shoe = session.scalar(
        select(Product).where(Product.source_product_id == "B0014806C4")
    )
    detail = client.get(f"/api/products/{shoe.id}").json()
    assert detail["description"].startswith("The Dunham Windsor Waterproof lace-up")
    assert "Rollbar support system" in detail["description"]
    assert detail["shop"]["name"] == "Demo Fashion Shop"

    pen = session.scalar(select(Product).where(Product.source_product_id == "B0BG2ZRKSD"))
    assert client.get(f"/api/products/{pen.id}").json()["name"].startswith("Mitsubishi Pencil")

    expected_brands = {
        "B0B69F13BG": "maruman",
        "B0B69K8XNX": "MIDORI",
        "B0B69RLHTZ": "ZEBRA",
        "B0BG2ZRKSD": "Mitsubishi",
    }
    products = session.scalars(
        select(Product).where(Product.source_product_id.in_(expected_brands))
    ).all()
    assert {
        product.source_product_id: client.get(f"/api/products/{product.id}").json()["brand"]
        for product in products
    } == expected_brands


def test_category_descendants_empty_and_unknown(catalog):
    client, session = catalog
    parent_id = session.scalar(select(Category.id).where(Category.slug == "dien-thoai-va-phu-kien"))
    shop_id = session.scalar(select(Shop.id).limit(1))
    grandchild = Category(slug="catalog-fixture-child", name="Child", parent_id=parent_id)
    empty = Category(slug="catalog-fixture-empty", name="Empty")
    session.add_all([grandchild, empty])
    session.flush()
    product = Product(
        shop_id=shop_id, category_id=grandchild.id, name="Grandchild product",
        description="Test product", unit_price=1000, status="active",
    )
    session.add(product)
    session.flush()
    product_id = str(product.id)
    session.commit()

    count = session.scalar(
        select(func.count()).select_from(Product).join(Category).where(
            Category.slug.in_(["dien-thoai-va-phu-kien", "thiet-bi-am-thanh", "may-tinh-va-phu-kien"])
        )
    )
    page = client.get("/api/products", params={"category": "dien-tu", "offset": count}).json()
    assert [item["id"] for item in page["items"]] == [product_id]
    assert page["items"][0]["primary_image_url"] is None
    assert page["items"][0]["in_stock"] is False
    assert client.get(f"/api/products/{product_id}").json()["image_urls"] == []
    assert client.get("/api/products?category=catalog-fixture-empty").json() == {
        "items": [], "next_offset": None,
    }
    unknown = client.get("/api/products?category=catalog-fixture-unknown")
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "Category not found"}


def test_pagination_on_seed(catalog):
    client, _ = catalog
    first = client.get("/api/products?limit=60").json()
    second = client.get(f"/api/products?limit=60&offset={first['next_offset']}").json()
    first_ids = [int(item["id"]) for item in first["items"]]
    second_ids = [int(item["id"]) for item in second["items"]]
    assert len(first_ids) == len(second_ids) == 60
    assert first_ids == sorted(first_ids)
    assert max(first_ids) < min(second_ids)
    assert second["next_offset"] == 120
    last = client.get("/api/products?offset=2999").json()
    assert len(last["items"]) == 1 and last["next_offset"] is None
    assert client.get("/api/products?offset=3000").json() == {"items": [], "next_offset": None}


def test_product_reads_live_price_stock_and_ordered_images(catalog):
    client, session = catalog
    product = session.scalar(select(Product).order_by(Product.id).limit(1))
    response = client.get(f"/api/products/{product.id}")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    detail = response.json()
    assert detail["id"] == str(product.id)
    assert detail["unit_price_vnd"] == str(product.unit_price)
    assert detail["shop"] == {"name": product.shop.name, "province_code": product.shop.province_code}
    assert detail["category_name"] == product.category.name
    assert detail["in_stock"] is True
    images = session.scalars(
        select(ProductImage.url).where(ProductImage.product_id == product.id).order_by(ProductImage.position)
    ).all()
    assert detail["image_urls"] == images and detail["primary_image_url"] == images[0]
    assert "source" not in detail and "source_product_id" not in detail

    stock = session.get(Inventory, product.id)
    stock.quantity = 0
    product.unit_price = 50000
    product_id = product.id
    session.commit()
    updated = client.get(f"/api/products/{product_id}").json()
    assert updated["unit_price_vnd"] == "50000"
    assert updated["in_stock"] is False
    first = client.get("/api/products?limit=1").json()["items"][0]
    assert first["id"] == str(product_id) and first["in_stock"] is False


@pytest.mark.parametrize("status", ["draft", "withdrawn"])
def test_unpublished_products_have_same_visibility_as_missing(catalog, status):
    client, session = catalog
    product = session.scalar(select(Product).order_by(Product.id).limit(1))
    product.status = status
    product_id = product.id
    session.commit()

    response = client.get(f"/api/products/{product_id}")
    missing = client.get("/api/products/9223372036854775807")
    assert response.status_code == missing.status_code == 404
    assert response.json() == missing.json() == {"detail": "Product not found"}
    assert client.get("/api/products?limit=1").json()["items"][0]["id"] != str(product_id)


@pytest.mark.parametrize(
    "path",
    [
        "/api/products?limit=0", "/api/products?limit=61", "/api/products?offset=-1",
        "/api/products?category=Invalid", "/api/products/0", "/api/products/1.0", "/api/products/not-a-number",
        "/api/products/9223372036854775808",
    ],
)
def test_invalid_catalog_inputs(path, catalog):
    client, _ = catalog
    assert client.get(path).status_code == 422


def test_catalog_database_failure_keeps_health_available(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://emarket@127.0.0.1:1/emarket")
    with TestClient(app) as client:
        assert client.get("/api/health").json() == {"status": "ok"}
        unavailable = client.get("/api/products")
        assert unavailable.status_code == 503
        assert unavailable.json() == {"detail": "Catalog temporarily unavailable"}


def test_missing_database_configuration_preserves_validation(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with TestClient(app) as client:
        assert client.get("/api/products").status_code == 503
        assert client.get("/api/products?limit=0").status_code == 422
        assert client.get("/api/products/0").status_code == 422


def test_openapi_documents_public_catalog_contract(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    paths = app.openapi()["paths"]
    assert set(paths) == {"/api/health", "/api/categories", "/api/products", "/api/products/{product_id}"}
    for path in ("/api/products", "/api/products/{product_id}"):
        assert {"200", "404", "422", "500", "503"} <= paths[path]["get"]["responses"].keys()
    params = {param["name"]: param["schema"] for param in paths["/api/products"]["get"]["parameters"]}
    assert params["limit"]["default"] == 24 and params["limit"]["maximum"] == 60
