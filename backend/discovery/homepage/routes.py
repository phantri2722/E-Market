from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from backend.commerce.accounts.authentication import BEARER_CREDENTIALS, SESSION, get_current_buyer, unauthorized
from backend.commerce.catalog.routes import ProductId
from backend.commerce.catalog.schemas import CatalogError

from .activity import record_product_view
from .queries import RankingExpired, list_popular_products
from .schemas import PopularCursor, PopularPage

router = APIRouter(prefix="/api/v1", tags=["Popular"])
NO_STORE = {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}


class RankingExpiredError(CatalogError):
    code: Literal["ranking_expired"]


@router.get("/popular", response_model=PopularPage, operation_id="listPopularProducts", responses={
    200: {"headers": NO_STORE},
    409: {"model": RankingExpiredError, "description": "The cursor's ranking expired", "headers": NO_STORE},
    503: {"model": CatalogError, "description": "Popularity temporarily unavailable", "headers": NO_STORE},
})
def get_popular(
    session: SESSION, limit: Annotated[int, Query(ge=1, le=50)] = 24,
    cursor: Annotated[str | None, Query(min_length=1, max_length=192, pattern=r"^[A-Za-z0-9_-]+$")] = None,
) -> PopularPage | JSONResponse:
    try:
        decoded = PopularCursor.decode(cursor) if cursor is not None else None
    except ValueError as exc:
        raise RequestValidationError([{
            "type": "value_error", "loc": ("query", "cursor"), "msg": "Invalid popularity cursor", "input": cursor,
        }]) from exc
    try:
        return list_popular_products(session, limit, decoded)
    except RankingExpired:
        return JSONResponse(status_code=409, content={"detail": "This ranking has expired. Open the latest Popular page.",
                                                      "code": "ranking_expired"})


@router.post("/products/{product_id}/views", operation_id="recordProductView", status_code=204,
             description="Record a visit using a buyer bearer token or the server-issued emarket_guest cookie. "
                         "Origin must match the configured storefront.",
             openapi_extra={"security": [{}]}, responses={
                 204: {"headers": NO_STORE | {"Set-Cookie": {"schema": {"type": "string"},
                                                          "description": "Issues a guest session when needed"}}},
                 401: {"model": CatalogError, "description": "Invalid buyer session"},
                 403: {"model": CatalogError, "description": "Role or origin rejected"},
                 404: {"model": CatalogError, "description": "Product not found"},
                 429: {"model": CatalogError, "description": "Guest view rate limit exceeded",
                       "headers": {"Retry-After": {"schema": {"type": "integer"}}}},
                 503: {"model": CatalogError, "description": "View ingestion temporarily unavailable"},
             })
def post_product_view(product_id: ProductId, request: Request, response: Response,
                      credentials: BEARER_CREDENTIALS, session: SESSION) -> None:
    auth = request.headers.getlist("authorization")
    if len(auth) > 1:
        raise unauthorized()
    buyer = get_current_buyer(credentials, session) if auth else None
    record_product_view(session, request, response, int(product_id), buyer)
