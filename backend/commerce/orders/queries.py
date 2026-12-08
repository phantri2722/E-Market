from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Inventory, Product, Shop

from .models import Checkout, OrderItem, Payment, PaymentAllocation, ShopOrder

MAX_INVENTORY = 2_147_483_647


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


def _buyer_order_headers(buyer_id: int):
    return (
        select(ShopOrder, Checkout, Shop, PaymentAllocation)
        .select_from(ShopOrder)
        .join(Checkout, Checkout.id == ShopOrder.checkout_id)
        .join(Shop, Shop.id == ShopOrder.shop_id)
        .join(PaymentAllocation, (PaymentAllocation.shop_order_id == ShopOrder.id) &
              (PaymentAllocation.checkout_id == ShopOrder.checkout_id))
        .where(Checkout.buyer_id == buyer_id)
    )


def list_buyer_orders(session: Session, buyer_id: int, limit: int, before_order_id: int | None):
    query = _buyer_order_headers(buyer_id)
    if before_order_id is not None:
        query = query.where(ShopOrder.id < before_order_id)
    return session.execute(query.order_by(ShopOrder.id.desc()).limit(limit + 1)).all()


def load_buyer_order(session: Session, buyer_id: int, order_id: int):
    return session.execute(
        _buyer_order_headers(buyer_id).add_columns(OrderItem)
        .join(OrderItem, OrderItem.shop_order_id == ShopOrder.id)
        .where(ShopOrder.id == order_id).order_by(OrderItem.product_id)
    ).all()


def lock_buyer_order(session: Session, buyer_id: int, order_id: int) -> ShopOrder | None:
    return session.scalar(
        select(ShopOrder).join(Checkout, Checkout.id == ShopOrder.checkout_id)
        .where(Checkout.buyer_id == buyer_id, ShopOrder.id == order_id)
        .with_for_update(of=ShopOrder).execution_options(populate_existing=True)
    )


def lock_order_allocation(session: Session, order: ShopOrder) -> PaymentAllocation | None:
    return session.scalar(
        select(PaymentAllocation).where(
            PaymentAllocation.shop_order_id == order.id, PaymentAllocation.checkout_id == order.checkout_id,
        ).with_for_update()
    )


def order_items(session: Session, order_id: int):
    return session.scalars(
        select(OrderItem).where(OrderItem.shop_order_id == order_id).order_by(OrderItem.product_id)
    ).all()


def restore_order_stock(session: Session, items: list[OrderItem]) -> bool:
    quantities = {item.product_id: item.quantity for item in items}
    product_ids = session.scalars(
        select(Product.id).where(Product.id.in_(quantities)).order_by(Product.id).with_for_update(key_share=True)
    ).all()
    for product_id in product_ids:
        quantity = quantities[product_id]
        statement = insert(Inventory).values(product_id=product_id, quantity=quantity)
        restored = session.scalar(statement.on_conflict_do_update(
            index_elements=[Inventory.product_id],
            set_={"quantity": Inventory.quantity + statement.excluded.quantity},
            where=Inventory.quantity <= MAX_INVENTORY - quantity,
        ).returning(Inventory.product_id))
        if restored is None:
            return False
    return True
