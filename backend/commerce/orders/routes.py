import os
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import AfterValidator

from backend.app.rate_limit import rate_limit
from backend.commerce.accounts.authentication import BUYER, SESSION
from backend.commerce.catalog.schemas import CatalogError

from . import service
from .schemas import (
    BuyerOrderDetail, BuyerOrderPage, CheckoutConfirmation, CheckoutConflictOut, CheckoutReceipt, OrderConflictOut,
    validate_bigint,
)

CheckoutId = Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
OrderId = CheckoutId
BeforeOrderId = Annotated[str, Query(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
OrderPageSize = Annotated[int, Query(ge=1, le=50)]
NO_STORE = {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}
RECEIPT_HEADERS = NO_STORE | {"Location": {"schema": {"type": "string"}}}
PRIVATE_RESPONSES = {
    401: {"model": CatalogError, "description": "Buyer session required", "headers": NO_STORE},
    422: {"description": "Validation Error", "headers": NO_STORE,
          "content": {"application/json": {"schema": {"$ref": "#/components/schemas/HTTPValidationError"}}}},
}

router = APIRouter(prefix="/api/v1/checkouts", tags=["Buyer checkout"], responses=PRIVATE_RESPONSES | {
    403: {"model": CatalogError, "description": "Checkout request is forbidden", "headers": NO_STORE},
    500: {"model": CatalogError, "description": "Unexpected checkout error", "headers": NO_STORE},
    503: {"model": CatalogError, "description": "Checkout temporarily unavailable", "headers": NO_STORE},
})
orders_router = APIRouter(prefix="/api/v1/orders", tags=["Buyer orders"], responses=PRIVATE_RESPONSES | {
    200: {"headers": NO_STORE},
    403: {"model": CatalogError, "description": "Order request is forbidden", "headers": NO_STORE},
    500: {"model": CatalogError, "description": "Unexpected order error", "headers": NO_STORE},
    503: {"model": CatalogError, "description": "Orders temporarily unavailable", "headers": NO_STORE},
})
ORDER_NOT_FOUND = {404: {"model": CatalogError, "description": "Order not found", "headers": NO_STORE}}


# Retries reuse the confirmation key, so a client within the limit never needs more than a few calls.
CHECKOUT_LIMIT = [Depends(rate_limit("checkout", int(os.environ.get("EMARKET_CHECKOUT_RATE_LIMIT", "30"))))]


@router.post("", status_code=201, operation_id="confirmBuyerCheckout", dependencies=CHECKOUT_LIMIT, responses={
    201: {"headers": RECEIPT_HEADERS},
    429: {"model": CatalogError, "description": "Too many checkout attempts from this client",
          "headers": NO_STORE | {"Retry-After": {"schema": {"type": "integer"}}}},
    200: {"model": CheckoutReceipt, "description": "Original receipt for an identical retry", "headers": RECEIPT_HEADERS},
    409: {"model": CheckoutConflictOut, "description": "Checkout or confirmation conflict", "headers": NO_STORE},
})
def confirm_checkout(body: CheckoutConfirmation, buyer: BUYER, session: SESSION, response: Response) -> CheckoutReceipt:
    receipt, created = service.confirm_checkout(session, buyer, body)
    response.status_code = 201 if created else 200
    response.headers["Location"] = f"/api/v1/checkouts/{receipt.checkout_id}"
    return receipt


@router.get("/{checkout_id}", operation_id="getBuyerCheckoutReceipt", responses={
    200: {"headers": NO_STORE},
    404: {"model": CatalogError, "description": "Checkout not found", "headers": NO_STORE},
})
def get_receipt(checkout_id: CheckoutId, buyer: BUYER, session: SESSION) -> CheckoutReceipt:
    return service.get_checkout_receipt(session, buyer.user_id, int(checkout_id))


@orders_router.get("", operation_id="listBuyerOrders")
def list_orders(
    buyer: BUYER, session: SESSION, limit: OrderPageSize = 20, before_order_id: BeforeOrderId | None = None,
) -> BuyerOrderPage:
    return service.list_buyer_orders(session, buyer.user_id, limit, int(before_order_id) if before_order_id else None)


@orders_router.get("/{order_id}", operation_id="getBuyerOrder", responses=ORDER_NOT_FOUND)
def get_order(order_id: OrderId, buyer: BUYER, session: SESSION) -> BuyerOrderDetail:
    return service.get_buyer_order(session, buyer.user_id, int(order_id))


@orders_router.post("/{order_id}/cancel", operation_id="cancelBuyerOrder", responses=ORDER_NOT_FOUND | {
    409: {"model": OrderConflictOut, "description": "Order cannot be cancelled", "headers": NO_STORE},
})
def cancel_order(order_id: OrderId, buyer: BUYER, session: SESSION) -> BuyerOrderDetail:
    return service.cancel_buyer_order(session, buyer, int(order_id))
