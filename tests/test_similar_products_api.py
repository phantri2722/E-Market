import numpy as np
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.commerce.catalog.models import Category, Inventory, Product, ProductImage
from backend.discovery.search.embeddings import DIMENSIONS, MODEL_VERSION, embedding_text, input_hash
from backend.discovery.search.models import ProductTextEmbedding
from backend.discovery.similar_products.image_embeddings import IMAGE_DIMENSIONS, IMAGE_MODEL_VERSION
from backend.discovery.similar_products.models import ProductImageEmbedding

from test_buyer_checkout import checkout_db


def direction(dimensions, cosine):
    vector = np.zeros(dimensions, dtype=np.float32)
    vector[0] = cosine
    vector[1] = np.sqrt(1 - cosine**2)
    return vector.tolist()


def product_vector(session, product, cosine):
    text = embedding_text(product.name, product.category.name, product.brand, product.description)
    assert text is not None
    session.add(ProductTextEmbedding(
        product_id=product.id, model_version=MODEL_VERSION, input_hash=input_hash(text),
        embedding=direction(DIMENSIONS, cosine),
    ))


def image_vector(session, product, cosine):
    image = ProductImage(product_id=product.id, position=0, url=f"https://m.media-amazon.com/{product.id}.jpg")
    session.add(image)
    session.flush()
    session.add(ProductImageEmbedding(
        image_id=image.id, model_version=IMAGE_MODEL_VERSION, input_hash=input_hash(image.url),
        embedding=direction(IMAGE_DIMENSIONS, cosine),
    ))
    return image.id


def add_product(session, reference, name, *, category_id=None, quantity=2, status="active"):
    product = Product(shop_id=reference.shop_id, category_id=category_id or reference.category_id,
                      name=name, description="Buyer catalog description", status=status, unit_price=1000)
    session.add(product)
    session.flush()
    session.add(Inventory(product_id=product.id, quantity=quantity))
    return product


def test_similar_products_fuses_the_two_rankings_and_uses_live_data(checkout_db):
    sessions, (reference_id, first_id) = checkout_db
    path = f"/api/v1/products/{reference_id}/similar"
    with sessions.begin() as session:
        reference = session.get(Product, int(reference_id))
        first = session.get(Product, int(first_id))
        reference.description = first.description = "Buyer catalog description"
        session.get(Inventory, reference.id).quantity = 0
        second = add_product(session, reference, "Strong image match")
        text_only = add_product(session, reference, "Text-only match")
        image_only = add_product(session, reference, "Image-only match")
        other = Category(slug="other", name="Other")
        session.add(other)
        session.flush()
        excluded = [
            add_product(session, reference, "Out of stock", quantity=0),
            add_product(session, reference, "Withdrawn", status="withdrawn"),
            add_product(session, reference, "Draft", status="draft"),
            add_product(session, reference, "Wrong category", category_id=other.id),
            add_product(session, reference, "Stale embedding"),
        ]
        for product in excluded:
            product_vector(session, product, 1)
            image_vector(session, product, 1)
        stale = excluded[-1]
        stale.description = "Changed text"
        stale.images[0].url = "https://m.media-amazon.com/replaced.jpg"
        for product, score in [(reference, 1), (first, 0.95), (second, 0.7), (text_only, 0.5)]:
            product_vector(session, product, score)
        reference_image = image_vector(session, reference, 1)
        for product, score in [(first, 0.1), (second, 0.95), (image_only, 1)]:
            image_vector(session, product, score)
        second_id, text_id, image_id = (str(item.id) for item in (second, text_only, image_only))

    with TestClient(app) as client:
        def results():
            response = client.get(path)
            assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store", response.text
            return response.json()["items"]

        assert [item["id"] for item in results()] == [first_id, second_id, text_id, image_id]
        with sessions.begin() as session:
            session.get(Product, int(first_id)).unit_price = 42
            session.get(Product, int(reference_id)).name = "No matching stored text vector"
        items = results()
        assert [item["id"] for item in items] == [image_id, second_id, first_id]
        assert items[-1]["unit_price_vnd"] == "42"
        with sessions.begin() as session:
            session.get(Product, int(reference_id)).name = "Hat"
            session.get(ProductImage, reference_image).url = "https://m.media-amazon.com/new.jpg"
        assert [item["id"] for item in results()] == [first_id, second_id, text_id]
        with sessions.begin() as session:
            session.get(Product, int(reference_id)).status = "withdrawn"
        assert client.get(path).status_code == 404
        assert client.get("/api/v1/products/0/similar").status_code == 422
        assert client.get("/api/v1/products/99999/similar").status_code == 404


def test_similar_products_returns_first_ten_and_empty_when_no_vectors(checkout_db):
    sessions, (reference_id, _) = checkout_db
    path = f"/api/v1/products/{reference_id}/similar"
    with TestClient(app) as client:
        assert client.get(path).json() == {"items": []}
        with sessions.begin() as session:
            reference = session.get(Product, int(reference_id))
            reference.description = "Comparable products"
            product_vector(session, reference, 1)
            ids = []
            for index in range(12):
                product = add_product(session, reference, f"Alternative {index}")
                product_vector(session, product, 1)
                ids.append(str(product.id))
        result = client.get(path)
        assert result.status_code == 200
        assert [item["id"] for item in result.json()["items"]] == ids[:10]
        response = client.get("/openapi.json").json()
        assert response["paths"]["/api/v1/products/{product_id}/similar"]["get"]["operationId"] == "listSimilarProducts"
        assert response["components"]["schemas"]["SimilarProducts"]["properties"]["items"]["maxItems"] == 10
