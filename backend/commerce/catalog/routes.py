from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import AfterValidator
from sqlalchemy.orm import Session

from backend.app.database import get_session

from . import queries
from .schemas import CatalogError, CategoryCollection, ProductCollection, ProductDetail

CatalogSession = Annotated[Session, Depends(get_session)]
CategorySlug = Annotated[str | None, Query(min_length=1, max_length=100, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]


def validate_product_id(value: str) -> str:
    if int(value) > 9_223_372_036_854_775_807:
        raise ValueError("Product ID exceeds the PostgreSQL bigint range")
    return value


ProductId = Annotated[
    str,
    Path(pattern=r"^[1-9][0-9]{0,18}$", description="A positive int64 as a decimal string."),
    AfterValidator(validate_product_id),
]

router = APIRouter(
    prefix="/api/v1",
    tags=["Catalog"],
    responses={
        200: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
        500: {"description": "Unexpected server error"},
        503: {"model": CatalogError, "description": "Catalog temporarily unavailable"},
    },
)


@router.get("/categories", operation_id="listCategories")
def list_categories(response: Response, session: CatalogSession) -> CategoryCollection:
    response.headers["Cache-Control"] = "no-store"
    return CategoryCollection(items=queries.list_categories(session))


@router.get(
    "/products",
    operation_id="listProducts",
    responses={404: {"model": CatalogError, "description": "Category not found"}},
)
def list_products(
    response: Response,
    session: CatalogSession,
    category: CategorySlug = None,
    limit: Annotated[int, Query(ge=1, le=60)] = 24,
    offset: Annotated[int, Query(ge=0, le=9_007_199_254_740_991)] = 0,
) -> ProductCollection:
    page = queries.list_products(session, category=category, limit=limit, offset=offset)
    if page is None:
        raise HTTPException(status_code=404, detail="Category not found")
    response.headers["Cache-Control"] = "no-store"
    return page


@router.get(
    "/products/{product_id}",
    operation_id="getProduct",
    responses={404: {"model": CatalogError, "description": "Product not found"}},
)
def get_product(product_id: ProductId, response: Response, session: CatalogSession) -> ProductDetail:
    product = queries.get_product(session, int(product_id))
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    response.headers["Cache-Control"] = "no-store"
    return product
