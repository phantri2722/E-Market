from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import AfterValidator

from backend.app.errors import ApiErrorOut
from backend.app.rate_limit import rate_limit
from backend.commerce.accounts.authentication import BUYER, SESSION
from backend.commerce.catalog.routes import CACHE_HEADERS, NOT_MODIFIED, CatalogSession, ProductId
from backend.commerce.catalog.schemas import CatalogError
from backend.commerce.orders.schemas import validate_bigint

from . import service
from .schemas import (
    BuyerReview, BuyerReviewCollection, ProductReportCreate, ProductReviewPage, ReportReceipt, ReviewCreate,
    ReviewPatch, ReviewReportCreate,
)

Identifier = Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
CursorId = Annotated[str, Query(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
NO_STORE = {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}
REPORT_LIMIT = [Depends(rate_limit("reports", 20))]
PRIVATE = {
    401: {"model": CatalogError, "description": "Buyer session required"},
    403: {"model": CatalogError, "description": "Buyer role or storefront origin required"},
}

router = APIRouter(prefix="/api/v1", tags=["Reviews and reports"], responses={
    200: {"headers": NO_STORE},
    500: {"model": CatalogError, "description": "Unexpected review error"},
    503: {"model": CatalogError, "description": "Reviews temporarily unavailable"},
})


@router.get("/products/{product_id}/reviews", operation_id="listProductReviews",
            responses=NOT_MODIFIED | {200: {"headers": CACHE_HEADERS},
                                      404: {"model": CatalogError, "description": "Product not found"}},
            description="Published reviews, newest first, with the aggregate rating of published reviews.")
def list_product_reviews(product_id: ProductId, session: CatalogSession, limit: Annotated[int, Query(ge=1, le=50)] = 10,
                         before_review_id: CursorId | None = None) -> ProductReviewPage:
    return service.product_reviews(session, int(product_id), limit,
                                   int(before_review_id) if before_review_id else None)


@router.post("/reviews", status_code=201, operation_id="createReview", responses=PRIVATE | {
    201: {"headers": NO_STORE | {"Location": {"schema": {"type": "string"}}}},
    404: {"model": CatalogError, "description": "Order item not found for this buyer"},
    409: {"model": ApiErrorOut, "description": "review_not_allowed or review_exists"},
})
def create_review(body: ReviewCreate, buyer: BUYER, session: SESSION, response: Response) -> BuyerReview:
    review = service.create_review(session, buyer, body)
    response.headers["Location"] = f"/api/v1/reviews/{review.id}"
    return review


@router.get("/orders/{order_id}/reviews", operation_id="listOrderReviews", responses=PRIVATE | {
    404: {"model": CatalogError, "description": "Order not found"},
})
def list_order_reviews(order_id: Identifier, buyer: BUYER, session: SESSION) -> BuyerReviewCollection:
    return service.order_reviews(session, buyer, int(order_id))


@router.patch("/reviews/{review_id}", operation_id="updateReview", responses=PRIVATE | {
    404: {"model": CatalogError, "description": "Review not found for this buyer"},
    409: {"model": ApiErrorOut, "description": "The review was removed"},
})
def update_review(review_id: Identifier, body: ReviewPatch, buyer: BUYER, session: SESSION) -> BuyerReview:
    return service.update_review(session, buyer, int(review_id), body)


@router.delete("/reviews/{review_id}", status_code=204, response_class=Response, operation_id="removeReview",
               responses=PRIVATE | {404: {"model": CatalogError, "description": "Review not found for this buyer"}},
               description="Remove your review. The item cannot be reviewed again. Repeating the call succeeds.")
def remove_review(review_id: Identifier, buyer: BUYER, session: SESSION) -> Response:
    service.remove_review(session, buyer, int(review_id))
    return Response(status_code=204)


@router.post("/reviews/{review_id}/reports", status_code=201, operation_id="reportReview",
             dependencies=REPORT_LIMIT, responses=PRIVATE | {
                 404: {"model": CatalogError, "description": "Published review not found"},
                 409: {"model": ApiErrorOut, "description": "own_review or already_reported"},
                 429: {"model": CatalogError, "description": "Too many reports"},
             })
def report_review(review_id: Identifier, body: ReviewReportCreate, buyer: BUYER, session: SESSION) -> ReportReceipt:
    return service.report_review(session, buyer, int(review_id), body)


@router.post("/products/{product_id}/reports", status_code=201, operation_id="reportProduct",
             dependencies=REPORT_LIMIT, responses=PRIVATE | {
                 404: {"model": CatalogError, "description": "Active product not found"},
                 409: {"model": ApiErrorOut, "description": "already_reported"},
                 429: {"model": CatalogError, "description": "Too many reports"},
             })
def report_product(product_id: ProductId, body: ProductReportCreate, buyer: BUYER, session: SESSION) -> ReportReceipt:
    return service.report_product(session, buyer, int(product_id), body)
