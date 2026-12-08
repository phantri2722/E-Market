"""Catalog writes shared by seller listing management and admin moderation.

Every change bumps the source version and appends its discovery event in the same transaction,
so the search, homepage, and product-page workers can replay changes safely (REQ-28, SPEC-29).
"""

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from backend.app.errors import ApiError
from backend.messaging.outbox import append_event

from .models import Category, Inventory, Product, ProductImage


def listing_event(session: Session, product: Product, routing_key: str) -> None:
    append_event(session, routing_key, {"product_id": product.id, "source_version": product.version})


def category_event(session: Session, category: Category, routing_key: str) -> None:
    append_event(session, routing_key, {"category_id": category.id, "source_version": category.version})


def category_by_slug(session: Session, slug: str) -> Category:
    category = session.scalar(select(Category).where(Category.slug == slug))
    if category is None:
        raise ApiError(422, "unknown_category", "Choose an existing category.")
    return category


def lock_product(session: Session, product_id: int, shop_id: int | None = None) -> Product | None:
    query = select(Product).where(Product.id == product_id)
    if shop_id is not None:
        query = query.where(Product.shop_id == shop_id)
    return session.scalar(query.with_for_update(of=Product).execution_options(populate_existing=True))


def set_stock(session: Session, product_id: int, quantity: int) -> None:
    inventory = session.get(Inventory, product_id, with_for_update=True)
    if inventory is None:
        session.add(Inventory(product_id=product_id, quantity=quantity))
    else:
        inventory.quantity = quantity


def replace_images(session: Session, product_id: int, urls: list[str]) -> None:
    session.execute(delete(ProductImage).where(ProductImage.product_id == product_id))
    session.flush()
    session.add_all(ProductImage(product_id=product_id, url=url, position=position)
                    for position, url in enumerate(urls))


def withdraw_product(session: Session, product: Product, *, moderated: bool = False) -> bool:
    """Withdraw a listing. Existing orders keep their purchased snapshot (REQ-15).

    Returns False when the listing was already withdrawn by the same kind of actor, so retries
    do not append a second event."""
    if product.status == "withdrawn" and (product.moderated_at is not None or not moderated):
        return False
    if moderated and product.moderated_at is None:
        product.moderated_at = session.scalar(select(func.clock_timestamp()))
    product.status = "withdrawn"
    product.version += 1
    session.flush()
    listing_event(session, product, "listing.withdrawn")
    return True
