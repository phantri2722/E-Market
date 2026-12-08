import numpy as np
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Category, Inventory, Product, ProductImage
from backend.commerce.catalog.queries import product_summary, product_summary_query
from backend.commerce.catalog.schemas import ProductSummary
from backend.discovery.homepage.profiles import current_product_vector, unit_vector
from backend.discovery.search.embeddings import MODEL_VERSION, input_hash
from backend.discovery.search.models import ProductTextEmbedding
from backend.discovery.search.ranking import reciprocal_rank_fusion

from .image_embeddings import IMAGE_DIMENSIONS, IMAGE_MODEL_VERSION
from .models import ProductImageEmbedding

SIMILAR_LIMIT = 10
MODALITY_LIMIT = 50


def vector_query():
    text = ProductTextEmbedding
    image = ProductImageEmbedding
    return (
        select(Product, Category.name, text.input_hash, text.embedding, ProductImage.url, image.input_hash, image.embedding)
        .join(Product.category)
        .outerjoin(text, and_(text.product_id == Product.id, text.model_version == MODEL_VERSION))
        .outerjoin(ProductImage, and_(ProductImage.product_id == Product.id, ProductImage.position == 0))
        .outerjoin(image, and_(image.image_id == ProductImage.id, image.model_version == IMAGE_MODEL_VERSION))
        .where(Product.status == "active")
    )


def image_vector(url: str | None, digest: str | None, embedding: list[float] | None) -> np.ndarray | None:
    if url and digest == input_hash(url):
        return unit_vector(embedding, dimensions=IMAGE_DIMENSIONS)
    return None


def rank_by_cosine(reference: np.ndarray | None, candidates: list[tuple[int, np.ndarray]]) -> list[int]:
    if reference is None:
        return []
    ranked = sorted(candidates, key=lambda item: (-float(item[1] @ reference), item[0]))
    return [product_id for product_id, _ in ranked[:MODALITY_LIMIT]]


def list_similar_products(session: Session, product_id: int) -> list[ProductSummary] | None:
    query = vector_query()
    reference = session.execute(query.where(Product.id == product_id)).one_or_none()
    if reference is None:
        return None
    text_reference = current_product_vector(*reference[:4])
    image_reference = image_vector(*reference[4:])
    if text_reference is None and image_reference is None:
        return []

    category_id = reference[0].category_id
    candidates = session.execute(query.join(Product.inventory).where(
        Product.id != product_id, Product.category_id == category_id, Inventory.quantity > 0,
    ))
    text_candidates = []
    image_candidates = []
    for row in candidates:
        if text_reference is not None and (vector := current_product_vector(*row[:4])) is not None:
            text_candidates.append((row[0].id, vector))
        if image_reference is not None and (vector := image_vector(*row[4:])) is not None:
            image_candidates.append((row[0].id, vector))

    text_rank = rank_by_cosine(text_reference, text_candidates)
    image_rank = rank_by_cosine(image_reference, image_candidates)
    ranked = reciprocal_rank_fusion(text_rank, image_rank, weights=(0.7, 0.3)) if text_rank and image_rank else text_rank or image_rank
    if not ranked:
        return []

    current_category = session.scalar(select(Product.category_id).where(Product.id == product_id, Product.status == "active"))
    if current_category is None:
        return None
    if current_category != category_id:
        return []
    current = session.execute(
        product_summary_query().execution_options(populate_existing=True).where(
            Product.id.in_(ranked), Product.category_id == category_id, Inventory.quantity > 0,
        ),
    )
    summaries = {row[0].id: product_summary(*row) for row in current}
    return [summaries[product_id] for product_id in ranked if product_id in summaries][:SIMILAR_LIMIT]
