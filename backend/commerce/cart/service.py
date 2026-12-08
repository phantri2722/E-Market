from itertools import groupby
from typing import Literal

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.commerce.accounts.authentication import CurrentBuyer, unauthorized
from backend.commerce.accounts.queries import get_active_session
from backend.commerce.catalog.models import Product
from backend.messaging.outbox import append_event

from . import queries
from .schemas import Availability, CartGroup, CartLine, CartOut, CartShop


class CartConflict(Exception):
    def __init__(self, code: Literal["product_unavailable", "insufficient_stock"], detail: str):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def _cart_contents(session: Session, buyer_id: int) -> CartOut:
    groups = []
    total = 0
    for _, rows in groupby(queries.cart_rows(session, buyer_id), key=lambda row: row[1].id):
        items = []
        subtotal = 0
        for item, shop, product, stock, image_url in rows:
            availability: Availability
            if product.status != "active":
                availability, stock = "unavailable", 0
            else:
                availability = "available" if stock >= item.quantity else "insufficient_stock"
            line_total = product.unit_price * item.quantity
            if availability == "available":
                subtotal += line_total
            items.append(CartLine(
                product_id=str(product.id), name=product.name, primary_image_url=image_url, quantity=item.quantity,
                available_quantity=stock, availability=availability, unit_price_vnd=str(product.unit_price),
                line_total_vnd=str(line_total),
            ))
        groups.append(CartGroup(
            shop=CartShop(id=str(shop.id), name=shop.name, province_code=shop.province_code),
            items=items, subtotal_vnd=str(subtotal),
        ))
        total += subtotal
    return CartOut(groups=groups, subtotal_vnd=str(total))


def _lock_cart(session: Session, buyer: CurrentBuyer, *, read: bool = False) -> None:
    if not queries.lock_buyer_cart(session, buyer.user_id, read=read):
        raise HTTPException(403, "Buyer access required")
    if get_active_session(session, buyer.user_id, buyer.session_id, lock=not read) is None:
        raise unauthorized()


def _insufficient_stock(stock: int) -> CartConflict:
    message = f"Only {stock} in stock. Check the quantity in your cart." if stock else "This product is out of stock."
    return CartConflict("insufficient_stock", message)


def _check_quantity(product: Product | None, stock: int, quantity: int) -> None:
    if product is None or product.status != "active":
        raise CartConflict("product_unavailable", "This product is unavailable.")
    if quantity > stock:
        raise _insufficient_stock(stock)


def _commit_cart(session: Session, buyer_id: int) -> CartOut:
    cart = _cart_contents(session, buyer_id)
    session.commit()
    return cart


def get_cart(session: Session, buyer: CurrentBuyer) -> CartOut:
    _lock_cart(session, buyer, read=True)
    return _cart_contents(session, buyer.user_id)


def add_item(session: Session, buyer: CurrentBuyer, product_id: int, quantity: int) -> CartOut:
    _lock_cart(session, buyer)
    product, stock = queries.lock_product_stock(session, product_id)
    if product is None:
        raise HTTPException(404, "Product not found")
    _check_quantity(product, stock, quantity)
    if not queries.increment_item(session, buyer.user_id, product_id, quantity, stock):
        raise _insufficient_stock(stock)
    append_event(session, "cart.item_added", {"shopper_id": buyer.user_id, "product_id": product_id})
    return _commit_cart(session, buyer.user_id)


def set_quantity(session: Session, buyer: CurrentBuyer, product_id: int, quantity: int) -> CartOut:
    _lock_cart(session, buyer)
    product, stock = queries.lock_product_stock(session, product_id)
    item = queries.lock_item(session, buyer.user_id, product_id)
    if item is None:
        raise HTTPException(404, "Cart item not found")
    _check_quantity(product, stock, quantity)
    item.quantity = quantity
    return _commit_cart(session, buyer.user_id)


def remove_item(session: Session, buyer: CurrentBuyer, product_id: int) -> CartOut:
    _lock_cart(session, buyer)
    queries.remove_item(session, buyer.user_id, product_id)
    return _commit_cart(session, buyer.user_id)
