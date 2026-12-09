import os
from datetime import UTC, datetime
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from backend.app.database import get_session
from backend.commerce.accounts.authentication import (
    BEARER_CREDENTIALS, BUYER, SESSION, get_current_buyer, unauthorized, valid_storefront_origin,
)
from backend.commerce.catalog.queries import SearchFilters, search_candidate_ids, search_product_summaries
from backend.commerce.catalog.schemas import CatalogError

from .hints import select_category_hint
from .schemas import (
    PRODUCT_PREVIEW_LIMIT, PreviewParameters, RankedPreviews, RankedProducts, RankRequest, SearchParameters,
    SearchHint, SearchPreviews, SearchProductPage, SearchSubmissionInput,
)
from .submissions import record_submission

router = APIRouter(prefix="/api/v1", tags=["Search"])
SEARCH_READ_RESPONSES = {
    200: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
    404: {"model": CatalogError, "description": "Category not found"},
    503: {"model": CatalogError, "description": "Search temporarily unavailable"},
}


def request_search[Result: BaseModel](path: str, request: RankRequest, model: type[Result]) -> Result:
    service_url = os.environ.get("SEARCH_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
    try:
        response = httpx.post(
            f"{service_url}{path}",
            json=request.model_dump(),
            timeout=httpx.Timeout(4, connect=0.5),
            trust_env=False,
        )
        response.raise_for_status()
        return model.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError):
        raise HTTPException(503, "Search temporarily unavailable") from None


def request_ranking(request: RankRequest) -> RankedProducts:
    return request_search("/internal/v1/search", request, RankedProducts)


@router.get(
    "/search",
    operation_id="searchProducts",
    responses=SEARCH_READ_RESPONSES,
)
def search_products(
    params: Annotated[SearchParameters, Query()],
    session: Annotated[Session, Depends(get_session)],
) -> SearchProductPage:
    filters = params.catalog_filters()
    candidate_ids = search_candidate_ids(session, filters)
    if candidate_ids is None:
        raise HTTPException(404, "Category not found")

    # Release the read transaction before the network call and recheck catalog eligibility on return.
    session.rollback()
    ranking = request_ranking(RankRequest(q=params.q, eligible_ids=candidate_ids))
    products = search_product_summaries(session, ranking.product_ids, filters)
    end = params.offset + params.limit
    return SearchProductPage(
        items=products[params.offset:end],
        next_offset=end if len(products) > end else None,
        total_count=len(products),
    )


@router.get(
    "/search/previews",
    operation_id="previewSearch",
    description="The category filter scopes product previews. Category suggestions cover the whole catalog.",
    responses=SEARCH_READ_RESPONSES,
)
def preview_search(
    params: Annotated[PreviewParameters, Query()],
    session: Annotated[Session, Depends(get_session)],
) -> SearchPreviews:
    filters = SearchFilters(category=params.category)
    candidate_ids = search_candidate_ids(session, filters)
    if candidate_ids is None:
        raise HTTPException(404, "Category not found")

    session.rollback()
    ranking = request_search(
        "/internal/v1/search/previews", RankRequest(q=params.q, eligible_ids=candidate_ids), RankedPreviews,
    )
    products = search_product_summaries(session, ranking.product_ids, filters)
    return SearchPreviews(products=products[:PRODUCT_PREVIEW_LIMIT], categories=ranking.categories)


@router.get(
    "/search/hint",
    operation_id="getSearchHint",
    description="Return the best available category for the authenticated buyer's search placeholder.",
    responses={
        200: SEARCH_READ_RESPONSES[200],
        401: {"model": CatalogError, "description": "Buyer session required"},
        403: {"model": CatalogError, "description": "Buyer role required"},
        503: SEARCH_READ_RESPONSES[503],
    },
)
def search_hint(buyer: BUYER, session: SESSION) -> SearchHint:
    return SearchHint(category=select_category_hint(session, buyer.user_id, datetime.now(UTC)))


@router.post(
    "/search-submissions",
    status_code=204,
    operation_id="recordSearchSubmission",
    description="Record a submitted query. Retry with the same ID, buyer identity, and trimmed query.",
    response_class=Response,
    openapi_extra={"security": [{}]},
    responses={
        204: {"description": "Submission saved or an identical submission already exists"},
        401: {"model": CatalogError, "description": "Invalid buyer session"},
        403: {"model": CatalogError, "description": "Role or origin rejected"},
        409: {"model": CatalogError, "description": "Submission ID already used for a different query or buyer"},
        503: {"model": CatalogError, "description": "Search temporarily unavailable"},
    },
)
def submit_search(
    submission: SearchSubmissionInput,
    request: Request,
    credentials: BEARER_CREDENTIALS,
    session: Annotated[Session, Depends(get_session)],
) -> Response:
    headers = request.headers.getlist("authorization")
    if len(headers) > 1:
        raise unauthorized()
    buyer = get_current_buyer(credentials, session) if headers else None
    if buyer and not valid_storefront_origin(request):
        raise HTTPException(403, "Request origin is not allowed")
    if not record_submission(session, submission, buyer.user_id if buyer else None):
        raise HTTPException(409, "Submission ID already used for a different query")
    session.commit()
    return Response(status_code=204)
