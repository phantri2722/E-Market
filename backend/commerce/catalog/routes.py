from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response
from pydantic import AfterValidator
from sqlalchemy.orm import Session

from backend.app.database import get_session

from . import queries
from .schemas import CatalogError, CategoryCollection, ProductCollection, ProductDetail, validate_product_id

CatalogSession = Annotated[Session, Depends(get_session)]
CategorySlug = Annotated[str | None, Query(min_length=1, max_length=100, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]


ProductId = Annotated[
    str,
    Path(pattern=r"^[1-9][0-9]{0,18}$", description="A positive int64 as a decimal string."),
    AfterValidator(validate_product_id),
]

CACHE_HEADERS = {
    "Cache-Control": {"description": "`public, no-cache`: caches must revalidate with If-None-Match before reuse",
                      "schema": {"type": "string"}},
    "ETag": {"description": "Weak entity tag of the representation", "schema": {"type": "string"}},
}
NOT_MODIFIED = {304: {"description": "Not Modified: If-None-Match matched the current ETag; no body",
                      "headers": CACHE_HEADERS}}


router = APIRouter(
    prefix="/api/v1",
    tags=["Catalog"],
    responses=NOT_MODIFIED | {
        200: {"headers": CACHE_HEADERS},
        500: {"description": "Unexpected server error"},
        503: {"model": CatalogError, "description": "Catalog temporarily unavailable"},
    },
)


@router.get("/categories", operation_id="listCategories", responses={200: {"headers": CACHE_HEADERS | {
    "Cache-Control": {"description": "`public, max-age=60`", "schema": {"type": "string"}}}}})
def list_categories(session: CatalogSession) -> CategoryCollection:
    return CategoryCollection(items=queries.list_categories(session))


DEPRECATION_HEADERS = CACHE_HEADERS | {
    "Deprecation": {"description": "RFC 9745 deprecation date (@unix-seconds)", "schema": {"type": "string"}},
    "Sunset": {"description": "RFC 8594 date after which v1 catalog reads return 410", "schema": {"type": "string"}},
    "Link": {"description": "successor-version link to the v2 resource", "schema": {"type": "string"}},
}


def _deprecate(response: Response, successor: str) -> None:
    from .v2 import deprecate_v1  # v2 imports this module; resolve at call time.

    deprecate_v1(response, successor)


@router.get(
    "/products",
    operation_id="listProducts",
    deprecated=True,
    description="Deprecated: use GET /api/v2/products (cursor paging, structured price). Sunset 2027-06-30.",
    responses={200: {"headers": DEPRECATION_HEADERS}, 404: {"model": CatalogError, "description": "Category not found"}},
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
    _deprecate(response, "/api/v2/products")
    return page


@router.get(
    "/products/{product_id}",
    operation_id="getProduct",
    deprecated=True,
    description="Deprecated: use GET /api/v2/products/{product_id}. v1 detail remains available until 2027-06-30.",
    responses={200: {"headers": DEPRECATION_HEADERS}, 404: {"model": CatalogError, "description": "Product not found"}},
)
def get_product(product_id: ProductId, response: Response, session: CatalogSession) -> ProductDetail:
    product = queries.get_product(session, int(product_id))
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    _deprecate(response, f"/api/v2/products/{product_id}")
    return product
