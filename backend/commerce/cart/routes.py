from fastapi import APIRouter

from backend.commerce.accounts.authentication import BUYER, SESSION
from backend.commerce.catalog.routes import ProductId
from backend.commerce.catalog.schemas import CatalogError

from . import service
from .schemas import AddCartItem, CartConflictOut, CartOut, CartQuantity

router = APIRouter(
    prefix="/api/v1/cart",
    tags=["Buyer cart"],
    responses={
        200: {"headers": {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}},
        401: {"model": CatalogError, "description": "Buyer session required"},
        403: {"model": CatalogError, "description": "Cart action is forbidden"},
        500: {"model": CatalogError, "description": "Unexpected cart error"},
        503: {"model": CatalogError, "description": "Cart temporarily unavailable"},
    },
)
MUTATION_ERRORS = {
    404: {"model": CatalogError, "description": "Product or cart item not found"},
    409: {"model": CartConflictOut, "description": "Product unavailable or insufficient stock"},
}


@router.get("", operation_id="getBuyerCart")
def get_cart(buyer: BUYER, session: SESSION) -> CartOut:
    return service.get_cart(session, buyer)


@router.post("/items", operation_id="addBuyerCartItem", responses=MUTATION_ERRORS)
def add_cart_item(body: AddCartItem, buyer: BUYER, session: SESSION) -> CartOut:
    return service.add_item(session, buyer, int(body.product_id), body.quantity)


@router.patch("/items/{product_id}", operation_id="updateBuyerCartItem", responses=MUTATION_ERRORS)
def change_cart_item(product_id: ProductId, body: CartQuantity, buyer: BUYER, session: SESSION) -> CartOut:
    return service.set_quantity(session, buyer, int(product_id), body.quantity)


@router.delete("/items/{product_id}", operation_id="removeBuyerCartItem")
def remove_cart_item(product_id: ProductId, buyer: BUYER, session: SESSION) -> CartOut:
    return service.remove_item(session, buyer, int(product_id))
