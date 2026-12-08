from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.commerce.accounts.models import User
from backend.commerce.catalog.models import Inventory, Product, ProductImage, Shop

from .models import CartItem


def lock_buyer_cart(session: Session, buyer_id: int, *, read: bool = False) -> bool:
    # Cart reads wait for in-flight writes. Reads for the same buyer can still run together.
    return session.scalar(
        select(User.id).where(User.id == buyer_id, User.role == "buyer")
        .with_for_update(read=read, key_share=not read)
    ) is not None


def cart_rows(session: Session, buyer_id: int):
    return session.execute(
        select(CartItem, Shop, Product, func.coalesce(Inventory.quantity, 0), ProductImage.url)
        .select_from(CartItem)
        .join(Product, Product.id == CartItem.product_id)
        .join(Shop, Shop.id == Product.shop_id)
        .outerjoin(Inventory, Inventory.product_id == Product.id)
        .outerjoin(ProductImage, and_(ProductImage.product_id == Product.id, ProductImage.position == 0))
        .where(CartItem.buyer_id == buyer_id)
        .order_by(Shop.name, Shop.id, Product.id)
    )


def lock_product_stock(session: Session, product_id: int) -> tuple[Product | None, int]:
    product = session.get(Product, product_id, with_for_update={"read": True})
    if product is None:
        return None, 0
    stock = session.scalar(
        select(Inventory.quantity).where(Inventory.product_id == product_id).with_for_update(read=True)
    )
    return product, stock or 0


def increment_item(session: Session, buyer_id: int, product_id: int, quantity: int, stock: int) -> bool:
    stmt = insert(CartItem).values(buyer_id=buyer_id, product_id=product_id, quantity=quantity)
    return session.scalar(
        stmt.on_conflict_do_update(
            index_elements=[CartItem.buyer_id, CartItem.product_id],
            set_={"quantity": CartItem.quantity + stmt.excluded.quantity},
            where=CartItem.quantity <= stock - quantity,
        ).returning(CartItem.product_id)
    ) is not None


def lock_item(session: Session, buyer_id: int, product_id: int) -> CartItem | None:
    return session.get(CartItem, (buyer_id, product_id), with_for_update=True)


def remove_item(session: Session, buyer_id: int, product_id: int) -> None:
    session.execute(delete(CartItem).where(CartItem.buyer_id == buyer_id, CartItem.product_id == product_id))


def cart_quantities(session: Session, buyer_id: int) -> dict[int, int]:
    return dict(session.execute(
        select(CartItem.product_id, CartItem.quantity).where(CartItem.buyer_id == buyer_id)
    ).all())


def clear_cart(session: Session, buyer_id: int) -> None:
    session.execute(delete(CartItem).where(CartItem.buyer_id == buyer_id))
