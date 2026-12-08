import re
from typing import Annotated

from fastapi import APIRouter, Header, Path, Query, Response
from pydantic import AfterValidator

from backend.app.errors import ApiErrorOut, precondition_failed
from backend.commerce.accounts.authentication import SELLER, SESSION
from backend.commerce.catalog.schemas import CatalogError
from backend.commerce.orders.schemas import validate_bigint

from . import service
from .schemas import (
    ListingStatus, OrderStatus, ProductCreate, ProductPatch, SellerOrderDetail, SellerOrderPage, SellerProduct,
    SellerProductPage, SellerShopCollection,
)

Identifier = Annotated[str, Path(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
CursorId = Annotated[str, Query(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]
PageSize = Annotated[int, Query(ge=1, le=50)]
NO_STORE = {"Cache-Control": {"schema": {"type": "string", "const": "no-store"}}}
ETAG = NO_STORE | {"ETag": {"description": "Quoted product version", "schema": {"type": "string"}}}
ETAG_PATTERN = re.compile(r'^(?:W/)?"?([1-9][0-9]{0,18})"?$')

router = APIRouter(prefix="/api/v1", tags=["Seller center"], responses={
    200: {"headers": NO_STORE},
    401: {"model": CatalogError, "description": "Session required"},
    403: {"model": CatalogError, "description": "Seller role or shop membership required"},
    404: {"model": CatalogError, "description": "Shop, order, or product not found"},
    500: {"model": CatalogError, "description": "Unexpected seller error"},
    503: {"model": CatalogError, "description": "Seller center temporarily unavailable"},
})
ORDER_CONFLICT = {409: {"model": ApiErrorOut, "description": "The order is not in a state that allows this step"}}
PRODUCT_ERRORS = {
    409: {"model": ApiErrorOut, "description": "Listing is under admin moderation"},
    412: {"model": ApiErrorOut, "description": "If-Match does not match the current version"},
}


def _etag(response: Response, product: SellerProduct) -> SellerProduct:
    response.headers["ETag"] = f'"{product.version}"'
    return product


def _if_match(value: str | None) -> int | None:
    if value is None or value.strip() == "*":
        return None
    match = ETAG_PATTERN.fullmatch(value.strip())
    if match is None:
        raise precondition_failed("If-Match must be the quoted product version from the ETag header.")
    return int(match.group(1))


@router.get("/users/me/shops", operation_id="listMyShops")
def list_my_shops(seller: SELLER, session: SESSION) -> SellerShopCollection:
    return service.my_shops(session, seller)


@router.get("/shops/{shop_id}/orders", operation_id="listShopOrders",
            description="Orders placed with the shop, newest first. Filter by status and page with the cursor.")
def list_shop_orders(
    shop_id: Identifier, seller: SELLER, session: SESSION, status: OrderStatus | None = None,
    limit: PageSize = 20, before_order_id: CursorId | None = None,
) -> SellerOrderPage:
    return service.list_orders(session, seller, int(shop_id), status, limit,
                               int(before_order_id) if before_order_id else None)


@router.get("/shops/{shop_id}/orders/{order_id}", operation_id="getShopOrder")
def get_shop_order(shop_id: Identifier, order_id: Identifier, seller: SELLER, session: SESSION) -> SellerOrderDetail:
    return service.get_order(session, seller, int(shop_id), int(order_id))


@router.post("/shops/{shop_id}/orders/{order_id}/dispatch", operation_id="dispatchShopOrder",
             responses=ORDER_CONFLICT,
             description="Custom method: record dispatch (paid -> shipping). Repeating it returns the current order.")
def dispatch_shop_order(shop_id: Identifier, order_id: Identifier, seller: SELLER,
                        session: SESSION) -> SellerOrderDetail:
    return service.dispatch_order(session, seller, int(shop_id), int(order_id))


@router.post("/shops/{shop_id}/orders/{order_id}/deliver", operation_id="deliverShopOrder",
             responses=ORDER_CONFLICT,
             description="Custom method: record delivery (shipping -> completed). Repeating it returns the current order.")
def deliver_shop_order(shop_id: Identifier, order_id: Identifier, seller: SELLER,
                       session: SESSION) -> SellerOrderDetail:
    return service.deliver_order(session, seller, int(shop_id), int(order_id))


@router.get("/shops/{shop_id}/products", operation_id="listShopProducts")
def list_shop_products(
    shop_id: Identifier, seller: SELLER, session: SESSION, status: ListingStatus | None = None,
    limit: PageSize = 20, before_product_id: CursorId | None = None,
) -> SellerProductPage:
    return service.list_products(session, seller, int(shop_id), status, limit,
                                 int(before_product_id) if before_product_id else None)


@router.post("/shops/{shop_id}/products", status_code=201, operation_id="createShopProduct", responses={
    201: {"headers": ETAG | {"Location": {"schema": {"type": "string"}}}},
    422: {"model": ApiErrorOut, "description": "Invalid listing or unknown category"},
})
def create_shop_product(shop_id: Identifier, body: ProductCreate, seller: SELLER, session: SESSION,
                        response: Response) -> SellerProduct:
    product = service.create_product(session, seller, int(shop_id), body)
    response.headers["Location"] = f"/api/v1/shops/{shop_id}/products/{product.id}"
    return _etag(response, product)


@router.get("/shops/{shop_id}/products/{product_id}", operation_id="getShopProduct",
            responses={200: {"headers": ETAG}})
def get_shop_product(shop_id: Identifier, product_id: Identifier, seller: SELLER, session: SESSION,
                     response: Response) -> SellerProduct:
    return _etag(response, service.get_product(session, seller, int(shop_id), int(product_id)))


@router.patch("/shops/{shop_id}/products/{product_id}", operation_id="updateShopProduct",
              responses=PRODUCT_ERRORS | {200: {"headers": ETAG}},
              description="Partial update with JSON Merge Patch semantics. Send If-Match with the ETag "
                          "to reject the edit when someone changed the listing meanwhile.")
def update_shop_product(
    shop_id: Identifier, product_id: Identifier, body: ProductPatch, seller: SELLER, session: SESSION,
    response: Response, if_match: Annotated[str | None, Header()] = None,
) -> SellerProduct:
    product = service.update_product(session, seller, int(shop_id), int(product_id), body, _if_match(if_match))
    return _etag(response, product)


@router.post("/shops/{shop_id}/products/{product_id}/withdraw", operation_id="withdrawShopProduct",
             responses={200: {"headers": ETAG}},
             description="Custom method: stop selling the listing. Existing orders keep their purchased details.")
def withdraw_shop_product(shop_id: Identifier, product_id: Identifier, seller: SELLER, session: SESSION,
                          response: Response) -> SellerProduct:
    return _etag(response, service.withdraw_product(session, seller, int(shop_id), int(product_id)))
