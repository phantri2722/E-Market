from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.commerce.accounts.models import User
from backend.commerce.catalog.models import Category, Inventory, Product, ProductImage, Shop, ShopMember
from backend.commerce.orders.models import Checkout, OrderItem, PaymentAllocation, ShopOrder


def member_shops(session: Session, user_id: int) -> list[Shop]:
    return list(session.scalars(
        select(Shop).join(ShopMember, ShopMember.shop_id == Shop.id)
        .where(ShopMember.user_id == user_id).order_by(Shop.id)
    ))


def is_member(session: Session, user_id: int, shop_id: int) -> bool:
    return session.get(ShopMember, (shop_id, user_id)) is not None


def _order_headers(shop_id: int):
    item_count = (
        select(func.coalesce(func.sum(OrderItem.quantity), 0))
        .where(OrderItem.shop_order_id == ShopOrder.id).scalar_subquery()
    )
    return (
        select(ShopOrder, Checkout, User.full_name, PaymentAllocation.amount, item_count)
        .select_from(ShopOrder)
        .join(Checkout, Checkout.id == ShopOrder.checkout_id)
        .join(User, User.id == Checkout.buyer_id)
        .join(PaymentAllocation, (PaymentAllocation.shop_order_id == ShopOrder.id)
              & (PaymentAllocation.checkout_id == ShopOrder.checkout_id))
        .where(ShopOrder.shop_id == shop_id)
    )


def list_shop_orders(session: Session, shop_id: int, status: str | None, limit: int, before_order_id: int | None):
    query = _order_headers(shop_id)
    if status is not None:
        query = query.where(ShopOrder.status == status)
    if before_order_id is not None:
        query = query.where(ShopOrder.id < before_order_id)
    return session.execute(query.order_by(ShopOrder.id.desc()).limit(limit + 1)).all()


def load_shop_order(session: Session, shop_id: int, order_id: int):
    return session.execute(_order_headers(shop_id).where(ShopOrder.id == order_id)).one_or_none()


def lock_shop_order(session: Session, shop_id: int, order_id: int) -> ShopOrder | None:
    return session.scalar(
        select(ShopOrder).where(ShopOrder.id == order_id, ShopOrder.shop_id == shop_id)
        .with_for_update().execution_options(populate_existing=True)
    )


def list_shop_products(session: Session, shop_id: int, status: str | None, limit: int,
                       before_product_id: int | None):
    query = (
        select(Product, Category.slug, Inventory.quantity)
        .join(Category, Category.id == Product.category_id)
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .where(Product.shop_id == shop_id)
    )
    if status is not None:
        query = query.where(Product.status == status)
    if before_product_id is not None:
        query = query.where(Product.id < before_product_id)
    return session.execute(query.order_by(Product.id.desc()).limit(limit + 1)).all()


def load_shop_product(session: Session, shop_id: int, product_id: int):
    return session.execute(
        select(Product, Category.slug, Inventory.quantity)
        .join(Category, Category.id == Product.category_id)
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .where(Product.shop_id == shop_id, Product.id == product_id)
        .execution_options(populate_existing=True)
    ).one_or_none()


def image_urls(session: Session, product_ids: list[int]) -> dict[int, list[str]]:
    urls: dict[int, list[str]] = {product_id: [] for product_id in product_ids}
    for product_id, url in session.execute(
        select(ProductImage.product_id, ProductImage.url)
        .where(ProductImage.product_id.in_(product_ids)).order_by(ProductImage.product_id, ProductImage.position)
    ):
        urls[product_id].append(url)
    return urls
