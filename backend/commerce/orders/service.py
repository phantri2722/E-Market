import json
from collections import defaultdict
from datetime import UTC
from hashlib import sha256
from itertools import groupby

from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.commerce.accounts.authentication import CurrentBuyer
from backend.commerce.cart import queries as cart_queries
from backend.commerce.cart.schemas import CartOut
from backend.commerce.cart.service import cart_contents, lock_cart
from backend.commerce.catalog.models import Product
from backend.messaging.outbox import append_event

from . import queries
from .models import Checkout, OrderItem, Payment, PaymentAllocation, ShopOrder
from .schemas import (
    MAX_AMOUNT, CheckoutCode, CheckoutConfirmation, CheckoutConflictOut, CheckoutReceipt, ReceiptItem, ReceiptOrder,
    ReceiptPayment, ReviewedItem,
)

class CheckoutConflict(Exception):
    def __init__(self, code: CheckoutCode, detail: str, cart: CartOut | None = None):
        super().__init__(detail)
        self.body = CheckoutConflictOut(code=code, detail=detail, cart=cart)


def _fingerprint(items: list[ReviewedItem]) -> str:
    ordered = sorted(items, key=lambda item: int(item.product_id))
    canonical = [[item.product_id, item.quantity, item.unit_price_vnd] for item in ordered]
    return sha256(json.dumps(canonical, separators=(",", ":")).encode("utf-8")).hexdigest()


def simulate_payment(amount_vnd: int) -> bool:
    return 0 < amount_vnd <= MAX_AMOUNT


def get_checkout_receipt(session: Session, buyer_id: int, checkout_id: int) -> CheckoutReceipt:
    rows = queries.load_receipt(session, buyer_id, checkout_id)
    if not rows:
        raise HTTPException(404, "Checkout not found")
    checkout, payment, _, _, _ = rows[0]
    orders = []
    for _, group in groupby(rows, key=lambda row: row[2].id):
        items = []
        for _, _, shop_order, allocation, item in group:
            items.append(ReceiptItem(
                product_id=str(item.product_id), purchased_name=item.purchased_name,
                unit_price_vnd=str(item.purchased_unit_price), quantity=item.quantity,
                line_total_vnd=str(item.purchased_unit_price * item.quantity),
            ))
        orders.append(ReceiptOrder(
            shop_order_id=str(shop_order.id), shop_id=str(shop_order.shop_id),
            allocation_vnd=str(allocation.amount), items=items,
        ))
    return CheckoutReceipt(
        checkout_id=str(checkout.id), confirmed_at=checkout.confirmed_at.astimezone(UTC),
        payment=ReceiptPayment(amount_vnd=str(payment.amount), paid_at=payment.paid_at.astimezone(UTC)),
        orders=orders,
    )


def confirm_checkout(session: Session, buyer: CurrentBuyer, body: CheckoutConfirmation) -> tuple[CheckoutReceipt, bool]:
    fingerprint = _fingerprint(body.items)
    quantities = {int(item.product_id): item.quantity for item in body.items}
    prices = {int(item.product_id): int(item.unit_price_vnd) for item in body.items}
    lock_cart(session, buyer)
    existing = queries.find_confirmation(session, buyer.user_id, body.confirmation_key)
    if existing is not None:
        if existing.confirmation_fingerprint != fingerprint:
            raise CheckoutConflict("confirmation_key_conflict", "This confirmation key was used for a different purchase.")
        return get_checkout_receipt(session, buyer.user_id, existing.id), False

    if cart_queries.cart_quantities(session, buyer.user_id) != quantities:
        raise CheckoutConflict("cart_changed", "Your cart changed. Review your updated cart.",
                               cart_contents(session, buyer.user_id))
    products, stock = queries.lock_checkout_products(session, sorted(quantities))
    if len(products) != len(quantities) or any(
        product.status != "active" or stock.get(product.id, 0) < quantities[product.id] for product in products
    ):
        raise CheckoutConflict("items_unavailable", "Some items can no longer be fulfilled.",
                               cart_contents(session, buyer.user_id))
    if any(product.unit_price != prices[product.id] for product in products):
        raise CheckoutConflict("price_changed", "Prices changed. Review the updated amounts and confirm again.",
                               cart_contents(session, buyer.user_id))

    shop_totals: dict[int, int] = defaultdict(int)
    for product in products:
        shop_totals[product.shop_id] += product.unit_price * quantities[product.id]
    total = sum(shop_totals.values())
    if total > MAX_AMOUNT:
        raise CheckoutConflict("total_out_of_range", "Reduce the quantity or remove items before checking out.")

    for product in products:
        if not queries.deduct_stock(session, product.id, quantities[product.id]):
            raise RuntimeError("Locked stock failed its checkout update")
    checkout = Checkout(buyer_id=buyer.user_id, confirmation_key=body.confirmation_key,
                        confirmation_fingerprint=fingerprint)
    session.add(checkout)
    session.flush()
    shop_orders = {shop_id: ShopOrder(checkout_id=checkout.id, shop_id=shop_id) for shop_id in sorted(shop_totals)}
    session.add_all(shop_orders.values())
    session.flush()
    _save_items(session, products, quantities, shop_orders)

    if not simulate_payment(total):
        raise CheckoutConflict("payment_declined", "The simulated payment declined. Your cart is still available.")
    session.add(Payment(checkout_id=checkout.id, amount=total))
    session.flush()
    for shop_id, order in shop_orders.items():
        session.add(PaymentAllocation(shop_order_id=order.id, checkout_id=checkout.id, amount=shop_totals[shop_id]))
        append_event(session, "order.paid", {"shop_order_id": order.id})
    cart_queries.clear_cart(session, buyer.user_id)
    receipt = get_checkout_receipt(session, buyer.user_id, checkout.id)
    session.commit()
    return receipt, True


def _save_items(session: Session, products: list[Product], quantities: dict[int, int], shop_orders: dict[int, ShopOrder]):
    session.add_all(OrderItem(
        shop_order_id=shop_orders[product.shop_id].id, product_id=product.id, purchased_name=product.name,
        purchased_unit_price=product.unit_price, quantity=quantities[product.id],
    ) for product in products)
    session.flush()
