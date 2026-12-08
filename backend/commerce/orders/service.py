import json
from collections import defaultdict
from datetime import UTC, datetime
from hashlib import sha256
from itertools import groupby

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.commerce.accounts.authentication import CurrentBuyer
from backend.commerce.cart import queries as cart_queries
from backend.commerce.cart.schemas import CartOut, CartShop
from backend.commerce.cart.service import cart_contents, lock_cart
from backend.commerce.catalog.models import Product, Shop
from backend.messaging.outbox import append_event

from . import queries
from .models import Checkout, OrderItem, Payment, PaymentAllocation, ShopOrder
from .schemas import (
    MAX_AMOUNT, BuyerOrderAllocation, BuyerOrderDetail, BuyerOrderPage, BuyerOrderSummary, CheckoutCode,
    CheckoutConfirmation, CheckoutConflictOut, CheckoutReceipt, OrderConflictCode, OrderConflictOut, ReceiptItem,
    ReceiptOrder, ReceiptPayment, ReviewedItem,
)


class CheckoutConflict(Exception):
    def __init__(self, code: CheckoutCode, detail: str, cart: CartOut | None = None):
        super().__init__(detail)
        self.body = CheckoutConflictOut(code=code, detail=detail, cart=cart)


class OrderConflict(Exception):
    def __init__(self, code: OrderConflictCode, detail: str):
        super().__init__(detail)
        self.body = OrderConflictOut(code=code, detail=detail)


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
            items.append(_purchased_item(item))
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


def _purchased_item(item: OrderItem) -> ReceiptItem:
    return ReceiptItem(
        product_id=str(item.product_id), purchased_name=item.purchased_name,
        unit_price_vnd=str(item.purchased_unit_price), quantity=item.quantity,
        line_total_vnd=str(item.purchased_unit_price * item.quantity),
    )


def _utc(timestamp: datetime | None) -> datetime | None:
    return timestamp.astimezone(UTC) if timestamp is not None else None


def _order_summary(order: ShopOrder, checkout: Checkout, shop: Shop, allocation: PaymentAllocation) -> BuyerOrderSummary:
    return BuyerOrderSummary(
        order_id=str(order.id), checkout_id=str(checkout.id), status=order.status,
        shop=CartShop(id=str(shop.id), name=shop.name, province_code=shop.province_code),
        placed_at=checkout.confirmed_at.astimezone(UTC),
        allocation=BuyerOrderAllocation(amount_vnd=str(allocation.amount), reversed_at=_utc(allocation.reversed_at)),
    )


def list_buyer_orders(session: Session, buyer_id: int, limit: int, before_order_id: int | None) -> BuyerOrderPage:
    rows = queries.list_buyer_orders(session, buyer_id, limit, before_order_id)
    items = [_order_summary(*row) for row in rows[:limit]]
    return BuyerOrderPage(items=items, next_before_order_id=items[-1].order_id if len(rows) > limit else None)


def get_buyer_order(session: Session, buyer_id: int, order_id: int) -> BuyerOrderDetail:
    rows = queries.load_buyer_order(session, buyer_id, order_id)
    if not rows:
        raise HTTPException(404, "Order not found")
    order, checkout, shop, allocation, _ = rows[0]
    return BuyerOrderDetail(
        **_order_summary(order, checkout, shop, allocation).model_dump(),
        dispatched_at=_utc(order.dispatched_at), delivered_at=_utc(order.delivered_at),
        cancelled_at=_utc(order.cancelled_at), items=[_purchased_item(row[4]) for row in rows],
    )


def cancel_buyer_order(session: Session, buyer: CurrentBuyer, order_id: int) -> BuyerOrderDetail:
    lock_cart(session, buyer)
    order = queries.lock_buyer_order(session, buyer.user_id, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    if order.status == "cancelled":
        return get_buyer_order(session, buyer.user_id, order_id)
    if order.status != "paid" or order.dispatched_at is not None:
        raise OrderConflict("order_not_cancellable", "This order can no longer be cancelled.")

    allocation = queries.lock_order_allocation(session, order)
    items = queries.order_items(session, order.id)
    purchased_amount = sum(item.purchased_unit_price * item.quantity for item in items)
    if allocation is None or allocation.reversed_at is not None or purchased_amount != allocation.amount:
        raise RuntimeError("Paid order is missing unreversed purchase records")
    if not queries.restore_order_stock(session, items):
        raise OrderConflict("inventory_capacity_exceeded", "Restoring stock would exceed inventory capacity.")

    cancelled_at = session.scalar(select(func.clock_timestamp()))
    order.status = "cancelled"
    order.cancelled_at = allocation.reversed_at = cancelled_at
    append_event(session, "order.cancelled", {"shop_order_id": order_id})
    detail = get_buyer_order(session, buyer.user_id, order_id)
    session.commit()
    return detail
