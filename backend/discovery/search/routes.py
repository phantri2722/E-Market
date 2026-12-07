import os
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy.orm import Session

from backend.app.database import get_session
from backend.commerce.catalog.queries import search_candidate_ids, search_product_summaries
from backend.commerce.catalog.schemas import CatalogError, ProductCollection

from .schemas import RankedProducts, RankRequest, SearchParameters

router = APIRouter(prefix="/api", tags=["Search"])


def request_ranking(request: RankRequest) -> RankedProducts:
    service_url = os.environ.get("SEARCH_SERVICE_URL", "http://127.0.0.1:8001").rstrip("/")
    try:
        response = httpx.post(
            f"{service_url}/internal/search",
            json=request.model_dump(),
            timeout=httpx.Timeout(4, connect=0.5),
            trust_env=False,
        )
        response.raise_for_status()
        return RankedProducts.model_validate_json(response.content)
    except (httpx.HTTPError, ValidationError):
        raise HTTPException(503, "Search temporarily unavailable") from None


@router.get(
    "/search",
    operation_id="searchProducts",
    responses={
        200: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
        404: {"model": CatalogError, "description": "Category not found"},
        503: {"model": CatalogError, "description": "Search temporarily unavailable"},
    },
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
