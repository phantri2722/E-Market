from collections import Counter
from datetime import UTC, date
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.commerce.orders.models import Checkout, OrderItem, Payment, ShopOrder
from backend.discovery.search.models import ProcessedEvent, SearchSubmission
from backend.messaging.rabbitmq import BINDINGS, CATEGORY_KEYS, HOMEPAGE_QUEUE, LISTING_KEYS, EventEnvelope

from .models import DailyProductActivityActor, DailyProductPopularity, OrderProductContribution, ProductActivity
from .profile_queries import request_profile_refresh

PositiveId = Annotated[int, Field(strict=True, gt=0, le=9_223_372_036_854_775_807)]


class ProductViewed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: PositiveId
    shopper_id: PositiveId | None = None
    guest_session_id: UUID | None = None

    @model_validator(mode="after")
    def check_actor(self) -> Self:
        if (self.shopper_id is None) == (self.guest_session_id is None):
            raise ValueError("Product views require exactly one actor")
        return self


class CartAdded(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: PositiveId
    shopper_id: PositiveId


class ShopOrderChanged(BaseModel):
    model_config = ConfigDict(extra="forbid")

    shop_order_id: PositiveId


class SearchSubmitted(BaseModel):
    submission_id: UUID


class CatalogProductChanged(BaseModel):
    product_id: PositiveId
    source_version: PositiveId


class CatalogCategoryChanged(BaseModel):
    category_id: PositiveId
    source_version: PositiveId


def _change_count(session: Session, product_id: int, day: date, column, delta: int) -> None:
    if delta < 0:
        changed = session.scalar(update(DailyProductPopularity).where(
            DailyProductPopularity.product_id == product_id, DailyProductPopularity.utc_day == day,
            column >= -delta,
        ).values({column.key: column + delta}).returning(DailyProductPopularity.product_id))
        if changed is None:
            raise ValueError("Popularity count is missing a recorded contribution")
        return

    stmt = insert(DailyProductPopularity).values(product_id=product_id, utc_day=day, **{column.key: delta})
    session.execute(stmt.on_conflict_do_update(
        index_elements=[DailyProductPopularity.product_id, DailyProductPopularity.utc_day],
        set_={column.key: column + getattr(stmt.excluded, column.key)},
    ))


def _record_activity(session: Session, event: EventEnvelope, activity: ProductViewed | CartAdded) -> None:
    viewed = isinstance(activity, ProductViewed)
    action = "view" if viewed else "cart_add"
    guest = activity.guest_session_id if viewed else None
    session.add(ProductActivity(
        event_id=event.event_id, product_id=activity.product_id, action=action, occurred_at=event.occurred_at,
        shopper_id=activity.shopper_id, guest_session_id=guest,
    ))
    day = event.occurred_at.astimezone(UTC).date()
    claimed = session.scalar(insert(DailyProductActivityActor).values(
        product_id=activity.product_id, utc_day=day, action=action,
        actor_kind="guest" if guest is not None else "buyer",
        actor_key=str(guest if guest is not None else activity.shopper_id),
    ).on_conflict_do_nothing().returning(DailyProductActivityActor.product_id))
    if claimed is not None:
        column = DailyProductPopularity.unique_viewers if viewed else DailyProductPopularity.unique_cart_adders
        _change_count(session, activity.product_id, day, column, 1)
    if activity.shopper_id is not None:
        request_profile_refresh(session, activity.shopper_id)


def reconcile_order_contributions(session: Session, shop_order_id: int, *, cancelled_event: bool = False) -> None:
    # Serialize distinct events for this order as well as concurrent commerce transitions.
    order = session.scalar(select(ShopOrder).where(ShopOrder.id == shop_order_id)
                           .with_for_update(key_share=True).execution_options(populate_existing=True))
    if order is None:
        raise ValueError("Shop order is missing")

    desired: dict[int, date] = {}
    if order.status in {"paid", "shipping", "completed"}:
        paid_at = session.scalar(select(Payment.paid_at).where(Payment.checkout_id == order.checkout_id))
        if paid_at is not None:
            products = session.scalars(select(OrderItem.product_id).where(OrderItem.shop_order_id == order.id))
            desired = dict.fromkeys(products, paid_at.astimezone(UTC).date())

    existing = {row.product_id: row for row in session.scalars(select(OrderProductContribution).where(
        OrderProductContribution.shop_order_id == order.id,
    ))}
    changes: Counter[tuple[int, date]] = Counter()
    for product_id, row in existing.items():
        target_day = desired.pop(product_id, None)
        if target_day == row.paid_utc_day:
            continue
        changes[product_id, row.paid_utc_day] -= 1
        if target_day is None:
            session.delete(row)
        else:
            row.paid_utc_day = target_day
            changes[product_id, target_day] += 1
    for product_id, day in desired.items():
        session.add(OrderProductContribution(shop_order_id=order.id, product_id=product_id, paid_utc_day=day))
        changes[product_id, day] += 1
    for (product_id, day), delta in sorted(changes.items()):
        if delta:
            _change_count(session, product_id, day, DailyProductPopularity.valid_paid_orders, delta)
    buyer_id = session.execute(select(Checkout.buyer_id).where(Checkout.id == order.checkout_id)).scalar_one()
    request_profile_refresh(session, buyer_id, invalidate=cancelled_event or order.status == "cancelled")


def apply_homepage_event(session: Session, event: EventEnvelope) -> bool:
    if event.schema_version != 1 or event.routing_key not in BINDINGS[HOMEPAGE_QUEUE]:
        raise ValueError("Unsupported homepage event")
    receipt = session.scalar(insert(ProcessedEvent).values(consumer=HOMEPAGE_QUEUE, event_id=event.event_id)
                             .on_conflict_do_nothing().returning(ProcessedEvent.event_id))
    if receipt is None:
        return False

    if event.routing_key == "product.viewed":
        _record_activity(session, event, ProductViewed.model_validate(event.payload))
    elif event.routing_key == "cart.item_added":
        _record_activity(session, event, CartAdded.model_validate(event.payload))
    elif event.routing_key == "search.submitted":
        submission = session.get(SearchSubmission, SearchSubmitted.model_validate(event.payload).submission_id)
        if submission is None:
            raise ValueError("Search submission is missing")
        if submission.shopper_id is not None:
            request_profile_refresh(session, submission.shopper_id)
    elif event.routing_key in LISTING_KEYS:
        CatalogProductChanged.model_validate(event.payload)
    elif event.routing_key in CATEGORY_KEYS:
        CatalogCategoryChanged.model_validate(event.payload)
    else:
        reconcile_order_contributions(session, ShopOrderChanged.model_validate(event.payload).shop_order_id,
                                      cancelled_event=event.routing_key == "order.cancelled")
    return True
