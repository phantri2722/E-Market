from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.errors import ApiError, conflict, precondition_failed
from backend.commerce.accounts.authentication import CurrentUser
from backend.commerce.audit import record_audit
from backend.commerce.catalog import management
from backend.commerce.catalog.models import Product, Shop
from backend.commerce.orders import queries as order_queries
from backend.commerce.orders.models import ShopOrder
from backend.commerce.orders.service import _purchased_item

from . import queries
from .schemas import (
    ProductCreate, ProductPatch, SellerOrderDetail, SellerOrderPage, SellerOrderSummary, SellerProduct,
    SellerProductPage, SellerShop, SellerShopCollection,
)


def _utc(value: datetime | None) -> datetime | None:
    return value.astimezone(UTC) if value is not None else None


def shop_view(shop: Shop) -> SellerShop:
    return SellerShop(id=str(shop.id), slug=shop.slug, name=shop.name, province_code=shop.province_code)


def my_shops(session: Session, seller: CurrentUser) -> SellerShopCollection:
    return SellerShopCollection(items=[shop_view(shop) for shop in queries.member_shops(session, seller.user_id)])


def require_shop(session: Session, seller: CurrentUser, shop_id: int) -> None:
    """Object-level authorization (OWASP API1): a seller acts only on shops they are a member of."""
    if session.get(Shop, shop_id) is None:
        raise HTTPException(404, "Shop not found")
    if not queries.is_member(session, seller.user_id, shop_id):
        raise HTTPException(403, "You do not manage this shop")


# Orders -----------------------------------------------------------------------------------------

def _order_summary(row) -> SellerOrderSummary:
    order, checkout, buyer_name, total, item_count = row
    return SellerOrderSummary(
        order_id=str(order.id), checkout_id=str(checkout.id), status=order.status, buyer_name=buyer_name,
        placed_at=checkout.confirmed_at.astimezone(UTC), total_vnd=str(total), item_count=int(item_count),
    )


def list_orders(session: Session, seller: CurrentUser, shop_id: int, status: str | None, limit: int,
                before_order_id: int | None) -> SellerOrderPage:
    require_shop(session, seller, shop_id)
    rows = queries.list_shop_orders(session, shop_id, status, limit, before_order_id)
    items = [_order_summary(row) for row in rows[:limit]]
    return SellerOrderPage(items=items, next_before_order_id=items[-1].order_id if len(rows) > limit else None)


def get_order(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> SellerOrderDetail:
    require_shop(session, seller, shop_id)
    row = queries.load_shop_order(session, shop_id, order_id)
    if row is None:
        raise HTTPException(404, "Order not found")
    order = row[0]
    return SellerOrderDetail(
        **_order_summary(row).model_dump(),
        dispatched_at=_utc(order.dispatched_at), delivered_at=_utc(order.delivered_at),
        cancelled_at=_utc(order.cancelled_at),
        items=[_purchased_item(item) for item in order_queries.order_items(session, order.id)],
    )


def _lock_order(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> ShopOrder:
    require_shop(session, seller, shop_id)
    order = queries.lock_shop_order(session, shop_id, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    return order


def dispatch_order(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> SellerOrderDetail:
    """paid -> shipping. The row lock serializes dispatch with buyer cancellation (SPEC-17)."""
    order = _lock_order(session, seller, shop_id, order_id)
    if order.status in {"shipping", "completed"}:
        session.rollback()
        return get_order(session, seller, shop_id, order_id)
    if order.status != "paid":
        raise conflict("order_not_dispatchable", "Only a paid order can be dispatched.")
    dispatched_at = session.scalar(select(func.clock_timestamp()))
    order.status, order.dispatched_at = "shipping", dispatched_at
    record_audit(session, seller.user_id, "order.dispatched", "shop_order", order.id, shop_id=shop_id)
    session.commit()
    return get_order(session, seller, shop_id, order_id)


def deliver_order(session: Session, seller: CurrentUser, shop_id: int, order_id: int) -> SellerOrderDetail:
    """shipping -> completed. Recorded delivery makes the order items eligible for reviews."""
    order = _lock_order(session, seller, shop_id, order_id)
    if order.status == "completed":
        session.rollback()
        return get_order(session, seller, shop_id, order_id)
    if order.status != "shipping":
        raise conflict("order_not_shipping", "Record dispatch before recording delivery.")
    delivered_at = session.scalar(select(func.clock_timestamp()))
    order.status, order.delivered_at = "completed", delivered_at
    record_audit(session, seller.user_id, "order.delivered", "shop_order", order.id, shop_id=shop_id)
    session.commit()
    return get_order(session, seller, shop_id, order_id)


# Products ---------------------------------------------------------------------------------------

def _product_view(product: Product, category_slug: str, quantity: int | None, urls: list[str]) -> SellerProduct:
    return SellerProduct(
        id=str(product.id), shop_id=str(product.shop_id), name=product.name, brand=product.brand,
        description=product.description, category_slug=category_slug, unit_price_vnd=str(product.unit_price),
        stock_quantity=quantity or 0, status=product.status, moderated=product.moderated_at is not None,
        image_urls=urls, version=product.version,
    )


def list_products(session: Session, seller: CurrentUser, shop_id: int, status: str | None, limit: int,
                  before_product_id: int | None) -> SellerProductPage:
    require_shop(session, seller, shop_id)
    rows = queries.list_shop_products(session, shop_id, status, limit, before_product_id)[:limit + 1]
    page = rows[:limit]
    urls = queries.image_urls(session, [row[0].id for row in page])
    items = [_product_view(product, slug, quantity, urls[product.id]) for product, slug, quantity in page]
    return SellerProductPage(items=items, next_before_product_id=items[-1].id if len(rows) > limit else None)


def get_product(session: Session, seller: CurrentUser, shop_id: int, product_id: int) -> SellerProduct:
    require_shop(session, seller, shop_id)
    row = queries.load_shop_product(session, shop_id, product_id)
    if row is None:
        raise HTTPException(404, "Product not found")
    product, slug, quantity = row
    return _product_view(product, slug, quantity, queries.image_urls(session, [product.id])[product.id])


def create_product(session: Session, seller: CurrentUser, shop_id: int, body: ProductCreate) -> SellerProduct:
    require_shop(session, seller, shop_id)
    category = management.category_by_slug(session, body.category_slug)
    product = Product(
        shop_id=shop_id, category_id=category.id, name=body.name, brand=body.brand,
        description=body.description, unit_price=int(body.unit_price_vnd), status=body.status,
    )
    session.add(product)
    session.flush()
    management.set_stock(session, product.id, body.stock_quantity)
    management.replace_images(session, product.id, body.image_urls)
    session.flush()
    management.listing_event(session, product, "listing.created")
    record_audit(session, seller.user_id, "product.created", "product", product.id, shop_id=shop_id)
    session.commit()
    return get_product(session, seller, shop_id, product.id)


def update_product(session: Session, seller: CurrentUser, shop_id: int, product_id: int, body: ProductPatch,
                   if_match: int | None) -> SellerProduct:
    require_shop(session, seller, shop_id)
    product = management.lock_product(session, product_id, shop_id)
    if product is None:
        raise HTTPException(404, "Product not found")
    if if_match is not None and if_match != product.version:
        raise precondition_failed()
    changes = body.model_fields_set
    if body.status == "active" and product.moderated_at is not None:
        raise ApiError(409, "listing_under_moderation", "An admin withdrew this listing. Contact support to restore it.")
    if "category_slug" in changes:
        product.category_id = management.category_by_slug(session, body.category_slug).id
    for field, column in (("name", "name"), ("brand", "brand"), ("description", "description"),
                          ("status", "status")):
        if field in changes:
            setattr(product, column, getattr(body, field))
    if "unit_price_vnd" in changes:
        product.unit_price = int(body.unit_price_vnd)
    if "stock_quantity" in changes:
        management.set_stock(session, product.id, body.stock_quantity)
    if "image_urls" in changes:
        management.replace_images(session, product.id, body.image_urls)
    product.version += 1
    session.flush()
    management.listing_event(session, product, "listing.updated")
    record_audit(session, seller.user_id, "product.updated", "product", product.id, shop_id=shop_id,
                 fields=sorted(changes))
    session.commit()
    return get_product(session, seller, shop_id, product_id)


def withdraw_product(session: Session, seller: CurrentUser, shop_id: int, product_id: int) -> SellerProduct:
    require_shop(session, seller, shop_id)
    product = management.lock_product(session, product_id, shop_id)
    if product is None:
        raise HTTPException(404, "Product not found")
    if management.withdraw_product(session, product):
        record_audit(session, seller.user_id, "product.withdrawn", "product", product.id, shop_id=shop_id)
        session.commit()
    else:
        session.rollback()
    return get_product(session, seller, shop_id, product_id)
