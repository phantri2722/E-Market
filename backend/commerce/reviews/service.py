from datetime import UTC
from decimal import ROUND_HALF_UP, Decimal

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.app.errors import ApiError, conflict
from backend.commerce.accounts.authentication import CurrentBuyer
from backend.commerce.accounts.models import User
from backend.commerce.catalog.models import Product
from backend.commerce.orders.models import Checkout, OrderItem, ShopOrder

from .models import ProductReport, Review, ReviewReport
from .schemas import (
    BuyerReview, BuyerReviewCollection, ProductReportCreate, ProductReviewPage, PublicReview, RatingSummary,
    ReportReceipt, ReviewCreate, ReviewPatch, ReviewReportCreate,
)


def author_name(full_name: str) -> str:
    parts = full_name.split()
    if len(parts) < 2:
        return full_name.strip() or "Buyer"
    return f"{parts[0]} {parts[-1][0]}."


def rating_summary(session: Session, product_id: int) -> RatingSummary:
    counts = dict(session.execute(
        select(Review.rating, func.count()).where(Review.product_id == product_id, Review.status == "published")
        .group_by(Review.rating)
    ).all())
    total = sum(counts.values())
    average = None
    if total:
        mean = Decimal(sum(rating * count for rating, count in counts.items())) / total
        average = str(mean.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    return RatingSummary(average=average, count=total,
                         distribution={str(star): counts.get(star, 0) for star in range(1, 6)})


def product_reviews(session: Session, product_id: int, limit: int, before_review_id: int | None) -> ProductReviewPage:
    if session.scalar(select(Product.id).where(Product.id == product_id, Product.status == "active")) is None:
        raise HTTPException(404, "Product not found")
    query = (select(Review, User.full_name).join(User, User.id == Review.buyer_id)
             .where(Review.product_id == product_id, Review.status == "published"))
    if before_review_id is not None:
        query = query.where(Review.id < before_review_id)
    rows = session.execute(query.order_by(Review.id.desc()).limit(limit + 1)).all()
    items = [PublicReview(
        id=str(review.id), rating=review.rating, body=review.body, author_name=author_name(name),
        created_at=review.created_at.astimezone(UTC), edited=review.version > 1,
    ) for review, name in rows[:limit]]
    return ProductReviewPage(summary=rating_summary(session, product_id), items=items,
                             next_before_review_id=items[-1].id if len(rows) > limit else None)


def _buyer_review(review: Review, order_id: int) -> BuyerReview:
    return BuyerReview(
        id=str(review.id), order_id=str(order_id), product_id=str(review.product_id), rating=review.rating,
        body=review.body, status=review.status, created_at=review.created_at.astimezone(UTC),
        updated_at=review.updated_at.astimezone(UTC),
    )


def _order_id(session: Session, review: Review) -> int:
    return session.execute(select(OrderItem.shop_order_id).where(OrderItem.id == review.order_item_id)).scalar_one()


def create_review(session: Session, buyer: CurrentBuyer, body: ReviewCreate) -> BuyerReview:
    """Only the purchaser of an item from a completed (delivered) order can review it, once (SPEC-19)."""
    order_id, product_id = int(body.order_id), int(body.product_id)
    row = session.execute(
        select(OrderItem.id, ShopOrder.status).join(ShopOrder, ShopOrder.id == OrderItem.shop_order_id)
        .join(Checkout, Checkout.id == ShopOrder.checkout_id)
        .where(Checkout.buyer_id == buyer.user_id, ShopOrder.id == order_id, OrderItem.product_id == product_id)
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "Order item not found")
    if row.status != "completed":
        raise conflict("review_not_allowed", "You can review an item after its delivery is recorded.")
    review = session.scalar(
        insert(Review).values(order_item_id=row.id, product_id=product_id, buyer_id=buyer.user_id,
                              rating=body.rating, body=body.body)
        .on_conflict_do_nothing(index_elements=[Review.order_item_id]).returning(Review)
    )
    if review is None:
        raise conflict("review_exists", "You already reviewed this item. Edit your existing review instead.")
    result = _buyer_review(review, order_id)
    session.commit()
    return result


def order_reviews(session: Session, buyer: CurrentBuyer, order_id: int) -> BuyerReviewCollection:
    owned = session.scalar(select(ShopOrder.id).join(Checkout, Checkout.id == ShopOrder.checkout_id)
                           .where(ShopOrder.id == order_id, Checkout.buyer_id == buyer.user_id))
    if owned is None:
        raise HTTPException(404, "Order not found")
    reviews = session.scalars(
        select(Review).join(OrderItem, OrderItem.id == Review.order_item_id)
        .where(OrderItem.shop_order_id == order_id, Review.buyer_id == buyer.user_id).order_by(Review.product_id)
    ).all()
    return BuyerReviewCollection(items=[_buyer_review(review, order_id) for review in reviews])


def _lock_own_review(session: Session, buyer: CurrentBuyer, review_id: int) -> Review:
    review = session.scalar(select(Review).where(Review.id == review_id, Review.buyer_id == buyer.user_id)
                            .with_for_update().execution_options(populate_existing=True))
    if review is None:
        raise HTTPException(404, "Review not found")
    return review


def update_review(session: Session, buyer: CurrentBuyer, review_id: int, body: ReviewPatch) -> BuyerReview:
    review = _lock_own_review(session, buyer, review_id)
    if review.status != "published":
        raise conflict("review_removed", "A removed review cannot be edited.")
    if body.rating is not None:
        review.rating = body.rating
    if body.body is not None:
        review.body = body.body
    review.version += 1
    review.updated_at = session.scalar(select(func.clock_timestamp()))
    session.flush()
    result = _buyer_review(review, _order_id(session, review))
    session.commit()
    return result


def remove_review(session: Session, buyer: CurrentBuyer, review_id: int) -> None:
    review = _lock_own_review(session, buyer, review_id)
    if review.status == "published":
        review.status = "removed_by_author"
        review.version += 1
        review.updated_at = session.scalar(select(func.clock_timestamp()))
    session.commit()


def report_review(session: Session, buyer: CurrentBuyer, review_id: int, body: ReviewReportCreate) -> ReportReceipt:
    review = session.scalar(select(Review).where(Review.id == review_id, Review.status == "published"))
    if review is None:
        raise HTTPException(404, "Review not found")
    if review.buyer_id == buyer.user_id:
        raise conflict("own_review", "You cannot report your own review.")
    report = session.scalar(
        insert(ReviewReport).values(review_id=review_id, reporter_id=buyer.user_id, reason=body.reason,
                                    details=body.details)
        .on_conflict_do_nothing(index_elements=[ReviewReport.review_id, ReviewReport.reporter_id])
        .returning(ReviewReport)
    )
    if report is None:
        raise conflict("already_reported", "You already reported this review.")
    receipt = ReportReceipt(id=str(report.id), status=report.status, created_at=report.created_at.astimezone(UTC))
    session.commit()
    return receipt


def report_product(session: Session, buyer: CurrentBuyer, product_id: int, body: ProductReportCreate) -> ReportReceipt:
    if session.scalar(select(Product.id).where(Product.id == product_id, Product.status == "active")) is None:
        raise HTTPException(404, "Product not found")
    report = session.scalar(
        insert(ProductReport).values(product_id=product_id, reporter_id=buyer.user_id, reason=body.reason,
                                     details=body.details)
        .on_conflict_do_nothing(index_elements=[ProductReport.product_id, ProductReport.reporter_id])
        .returning(ProductReport)
    )
    if report is None:
        raise ApiError(409, "already_reported", "You already reported this listing.")
    receipt = ReportReceipt(id=str(report.id), status=report.status, created_at=report.created_at.astimezone(UTC))
    session.commit()
    return receipt
