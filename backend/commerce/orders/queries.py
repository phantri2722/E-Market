from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Inventory, Product

from .models import Checkout, OrderItem, Payment, PaymentAllocation, ShopOrder


def find_confirmation(session: Session, buyer_id: int, key: UUID) -> Checkout | None:
    return session.scalar(select(Checkout).where(Checkout.buyer_id == buyer_id, Checkout.confirmation_key == key))


def lock_checkout_products(session: Session, product_ids: list[int]) -> tuple[list[Product], dict[int, int]]:
    products = session.scalars(
        select(Product).where(Product.id.in_(product_ids)).order_by(Product.id)
        .with_for_update(read=True).execution_options(populate_existing=True)
    ).all()
    stock = session.execute(
        select(Inventory.product_id, Inventory.quantity).where(Inventory.product_id.in_(product_ids))
        .order_by(Inventory.product_id).with_for_update(key_share=True)
    ).all()
    return list(products), dict(stock)


def deduct_stock(session: Session, product_id: int, quantity: int) -> bool:
    active = select(Product.id).where(Product.id == product_id, Product.status == "active").exists()
    return session.scalar(
        update(Inventory).where(Inventory.product_id == product_id, Inventory.quantity >= quantity, active)
        .values(quantity=Inventory.quantity - quantity).returning(Inventory.product_id)
    ) is not None


def load_receipt(session: Session, buyer_id: int, checkout_id: int):
    return session.execute(
        select(Checkout, Payment, ShopOrder, PaymentAllocation, OrderItem)
        .select_from(Checkout)
        .join(Payment, Payment.checkout_id == Checkout.id)
        .join(ShopOrder, ShopOrder.checkout_id == Checkout.id)
        .join(PaymentAllocation, (PaymentAllocation.shop_order_id == ShopOrder.id) &
              (PaymentAllocation.checkout_id == Checkout.id))
        .join(OrderItem, OrderItem.shop_order_id == ShopOrder.id)
        .where(Checkout.buyer_id == buyer_id, Checkout.id == checkout_id)
        .order_by(ShopOrder.shop_id, OrderItem.product_id)
    ).all()
