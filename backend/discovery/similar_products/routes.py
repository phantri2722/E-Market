from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.commerce.catalog.routes import CatalogSession, ProductId
from backend.commerce.catalog.schemas import CatalogError, ProductSummary

from .queries import SIMILAR_LIMIT, list_similar_products

router = APIRouter(prefix="/api/v1", tags=["Similar Products"])


class SimilarProducts(BaseModel):
    items: list[ProductSummary] = Field(max_length=SIMILAR_LIMIT)


@router.get("/products/{product_id}/similar", operation_id="listSimilarProducts", responses={
    200: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
    404: {"model": CatalogError, "description": "Product not found"},
    503: {"model": CatalogError, "description": "Similar products temporarily unavailable"},
})
def similar_products(product_id: ProductId, session: CatalogSession) -> SimilarProducts:
    items = list_similar_products(session, int(product_id))
    if items is None:
        raise HTTPException(404, "Product not found")
    return SimilarProducts(items=items)
