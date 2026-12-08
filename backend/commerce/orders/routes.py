from typing import Annotated

from fastapi import APIRouter, Path, Response
from pydantic import AfterValidator

from backend.commerce.accounts.authentication import BUYER, SESSION
from backend.commerce.catalog.schemas import CatalogError

from . import service
from .schemas import CheckoutConfirmation, CheckoutConflictOut, CheckoutReceipt, validate_bigint

CheckoutId = Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
NO_STORE = {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}
RECEIPT_HEADERS = NO_STORE | {"Location": {"schema": {"type": "string"}}}

router = APIRouter(prefix="/api/v1/checkouts", tags=["Buyer checkout"], responses={
    401: {"model": CatalogError, "description": "Buyer session required", "headers": NO_STORE},
    403: {"model": CatalogError, "description": "Checkout request is forbidden", "headers": NO_STORE},
    422: {"description": "Validation Error", "headers": NO_STORE,
          "content": {"application/json": {"schema": {"$ref": "#/components/schemas/HTTPValidationError"}}}},
    500: {"model": CatalogError, "description": "Unexpected checkout error", "headers": NO_STORE},
    503: {"model": CatalogError, "description": "Checkout temporarily unavailable", "headers": NO_STORE},
})


@router.post("", status_code=201, operation_id="confirmBuyerCheckout", responses={
    201: {"headers": RECEIPT_HEADERS},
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
