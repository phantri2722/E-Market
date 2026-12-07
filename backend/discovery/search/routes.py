import os
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session

from backend.app.database import get_session
from backend.commerce.catalog.queries import SearchFilters, search_candidate_ids, search_product_summaries
from backend.commerce.catalog.schemas import CatalogError, ProductCollection

from .schemas import (
    PRODUCT_PREVIEW_LIMIT, PreviewParameters, RankedPreviews, RankedProducts, RankRequest, SearchParameters,
    SearchPreviews, SearchSubmissionInput,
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
) -> ProductCollection:
    filters = params.catalog_filters()
    candidate_ids = search_candidate_ids(session, filters)
    if candidate_ids is None:
        raise HTTPException(404, "Category not found")

    # Release the read transaction before the network call and recheck catalog eligibility on return.
    session.rollback()
    ranking = request_ranking(RankRequest(q=params.q, eligible_ids=candidate_ids))
    products = search_product_summaries(session, ranking.product_ids, filters)
    end = params.offset + params.limit
    return ProductCollection(
        items=products[params.offset:end],
        next_offset=end if len(products) > end else None,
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


@router.post(
    "/search-submissions",
    status_code=204,
    operation_id="recordSearchSubmission",
    description="Record a submitted query and queue its event in the same transaction. Retry with the same ID and trimmed query.",
    response_class=Response,
    responses={
        204: {"description": "Submission saved or an identical submission already exists"},
        409: {"model": CatalogError, "description": "Submission ID already used for a different query"},
        503: {"model": CatalogError, "description": "Search temporarily unavailable"},
    },
)
def submit_search(
    submission: SearchSubmissionInput,
    session: Annotated[Session, Depends(get_session)],
) -> Response:
    if not record_submission(session, submission):
        raise HTTPException(409, "Submission ID already used for a different query")
    session.commit()
    return Response(status_code=204)
