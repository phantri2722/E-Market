from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.app import circuit_breaker, dependencies_health, observability
from backend.app.errors import ApiError, conflict
from backend.commerce.accounts import service as account_service
from backend.commerce.accounts.authentication import CurrentUser
from backend.commerce.accounts.models import User
from backend.commerce.audit import record_audit
from backend.commerce.catalog import management
from backend.commerce.catalog.models import Category, Product, Shop, ShopMember
from backend.commerce.reviews.models import ProductReport, Review, ReviewReport
from backend.messaging.outbox import OutboxEvent

from .schemas import (
    AdminCategory, AdminCategoryCollection, AdminShop, AdminShopCollection, AdminUser, AdminUserPage,
    Alert, CategoryCreate, CategoryPatch, CircuitStatus, DependencyStatus, OutboxStatus, ProductDecision, ProductReportOut, ProductReportPage,
    ReportedProduct, ReportedReview, ReviewDecision, ReviewReportOut, ReviewReportPage, QueueStatus, RouteMetrics, ShopCreate,
    ShopMembership, ShopMembershipCollection, StaffCreate, SystemStatus,
)


def _utc(value: datetime | None) -> datetime | None:
    return value.astimezone(UTC) if value is not None else None


def _now(session: Session) -> datetime:
    return session.scalar(select(func.clock_timestamp()))


# Categories -------------------------------------------------------------------------------------

def _category_view(category: Category, product_count: int) -> AdminCategory:
    return AdminCategory(id=str(category.id), slug=category.slug, name=category.name,
                         parent_id=str(category.parent_id) if category.parent_id else None,
                         version=category.version, product_count=product_count)


def _product_counts(session: Session) -> dict[int, int]:
    return dict(session.execute(select(Product.category_id, func.count()).group_by(Product.category_id)).all())


def list_categories(session: Session) -> AdminCategoryCollection:
    counts = _product_counts(session)
    categories = session.scalars(select(Category).order_by(Category.name, Category.id)).all()
    return AdminCategoryCollection(items=[_category_view(c, counts.get(c.id, 0)) for c in categories])


def _get_category(session: Session, category_id: int, *, lock: bool = False) -> Category:
    category = session.get(Category, category_id, with_for_update=lock)
    if category is None:
        raise HTTPException(404, "Category not found")
    return category


def _require_parent(session: Session, parent_id: int | None) -> None:
    if parent_id is not None and session.get(Category, parent_id) is None:
        raise ApiError(422, "unknown_parent", "Choose an existing parent category.")


def create_category(session: Session, admin: CurrentUser, body: CategoryCreate) -> AdminCategory:
    parent_id = int(body.parent_id) if body.parent_id else None
    _require_parent(session, parent_id)
    category = session.scalar(
        insert(Category).values(name=body.name, slug=body.slug, parent_id=parent_id)
        .on_conflict_do_nothing(index_elements=[Category.slug]).returning(Category)
    )
    if category is None:
        raise conflict("slug_taken", "Another category already uses that slug.")
    management.category_event(session, category, "category.created")
    record_audit(session, admin.user_id, "category.created", "category", category.id, slug=body.slug)
    result = _category_view(category, 0)
    session.commit()
    return result


def _ancestor_ids(session: Session, category_id: int) -> set[int]:
    rows = session.execute(text("""
        WITH RECURSIVE ancestors(id, parent_id) AS (
            SELECT id, parent_id FROM categories WHERE id = :start
            UNION
            SELECT c.id, c.parent_id FROM categories c JOIN ancestors a ON c.id = a.parent_id
        )
        SELECT id FROM ancestors
    """), {"start": category_id}).scalars()
    return set(rows)


def update_category(session: Session, admin: CurrentUser, category_id: int, body: CategoryPatch) -> AdminCategory:
    changes = body.model_fields_set
    if "parent_id" in changes:
        # Serialize hierarchy changes so two concurrent moves cannot form a cycle (SPEC-04).
        session.execute(text("LOCK TABLE categories IN SHARE ROW EXCLUSIVE MODE"))
    category = _get_category(session, category_id, lock=True)
    events = []
    if "name" in changes and body.name != category.name:
        category.name = body.name
        events.append("category.renamed")
    if "parent_id" in changes:
        parent_id = int(body.parent_id) if body.parent_id else None
        if parent_id != category.parent_id:
            _require_parent(session, parent_id)
            if parent_id is not None and category.id in _ancestor_ids(session, parent_id):
                raise conflict("category_cycle", "A category cannot move under itself or one of its descendants.")
            category.parent_id = parent_id
            events.append("category.moved")
    if events:
        category.version += 1
        session.flush()
        for routing_key in events:
            management.category_event(session, category, routing_key)
        record_audit(session, admin.user_id, "category.updated", "category", category.id, changes=events)
    result = _category_view(category, _product_counts(session).get(category.id, 0))
    session.commit()
    return result


# Users and shops --------------------------------------------------------------------------------

def _user_view(user: User) -> AdminUser:
    return AdminUser(id=str(user.id), email=user.email, full_name=user.full_name, role=user.role)


def list_users(session: Session, role: str | None, limit: int, before_user_id: int | None) -> AdminUserPage:
    query = select(User)
    if role is not None:
        query = query.where(User.role == role)
    if before_user_id is not None:
        query = query.where(User.id < before_user_id)
    users = session.scalars(query.order_by(User.id.desc()).limit(limit + 1)).all()
    items = [_user_view(user) for user in users[:limit]]
    return AdminUserPage(items=items, next_before_user_id=items[-1].id if len(users) > limit else None)


def create_staff(session: Session, admin: CurrentUser, body: StaffCreate) -> AdminUser:
    user = account_service.create_staff_user(session, body.email, body.full_name, body.role,
                                             body.password.get_secret_value())
    record_audit(session, admin.user_id, "user.created", "user", user.id, role=body.role)
    result = _user_view(user)
    session.commit()
    return result


def _shop_counts(session: Session) -> tuple[dict[int, int], dict[int, int]]:
    members = dict(session.execute(select(ShopMember.shop_id, func.count()).group_by(ShopMember.shop_id)).all())
    products = dict(session.execute(select(Product.shop_id, func.count()).group_by(Product.shop_id)).all())
    return members, products


def _shop_view(shop: Shop, members: dict[int, int], products: dict[int, int]) -> AdminShop:
    return AdminShop(id=str(shop.id), slug=shop.slug, name=shop.name, province_code=shop.province_code,
                     member_count=members.get(shop.id, 0), product_count=products.get(shop.id, 0))


def list_shops(session: Session) -> AdminShopCollection:
    members, products = _shop_counts(session)
    return AdminShopCollection(items=[_shop_view(shop, members, products)
                                      for shop in session.scalars(select(Shop).order_by(Shop.id))])


def create_shop(session: Session, admin: CurrentUser, body: ShopCreate) -> AdminShop:
    shop = session.scalar(insert(Shop).values(slug=body.slug, name=body.name, province_code=body.province_code)
                          .on_conflict_do_nothing(index_elements=[Shop.slug]).returning(Shop))
    if shop is None:
        raise conflict("slug_taken", "Another shop already uses that slug.")
    record_audit(session, admin.user_id, "shop.created", "shop", shop.id)
    result = _shop_view(shop, {}, {})
    session.commit()
    return result


def _require_shop(session: Session, shop_id: int) -> Shop:
    shop = session.get(Shop, shop_id)
    if shop is None:
        raise HTTPException(404, "Shop not found")
    return shop


def list_members(session: Session, shop_id: int) -> ShopMembershipCollection:
    _require_shop(session, shop_id)
    rows = session.execute(select(ShopMember, User).join(User, User.id == ShopMember.user_id)
                           .where(ShopMember.shop_id == shop_id).order_by(User.id)).all()
    return ShopMembershipCollection(items=[ShopMembership(shop_id=str(member.shop_id), user_id=str(user.id),
                                                          email=user.email, full_name=user.full_name)
                                           for member, user in rows])


def add_member(session: Session, admin: CurrentUser, shop_id: int, user_id: int) -> tuple[ShopMembership, bool]:
    """Idempotent PUT on the association resource. Returns whether a membership was created."""
    _require_shop(session, shop_id)
    user = session.get(User, user_id)
    if user is None:
        raise HTTPException(404, "User not found")
    if user.role != "seller":
        raise ApiError(422, "not_a_seller", "Only seller accounts can join a shop.")
    created = session.scalar(insert(ShopMember).values(shop_id=shop_id, user_id=user_id)
                             .on_conflict_do_nothing().returning(ShopMember.user_id)) is not None
    if created:
        record_audit(session, admin.user_id, "shop.member_added", "shop", shop_id, user_id=user_id)
    session.commit()
    return ShopMembership(shop_id=str(shop_id), user_id=str(user.id), email=user.email,
                          full_name=user.full_name), created


def remove_member(session: Session, admin: CurrentUser, shop_id: int, user_id: int) -> None:
    _require_shop(session, shop_id)
    member = session.get(ShopMember, (shop_id, user_id))
    if member is not None:
        session.delete(member)
        record_audit(session, admin.user_id, "shop.member_removed", "shop", shop_id, user_id=user_id)
    session.commit()


# Moderation -------------------------------------------------------------------------------------

def _review_report_view(report: ReviewReport, review: Review, product_name: str) -> ReviewReportOut:
    return ReviewReportOut(
        id=str(report.id), status=report.status, reason=report.reason, details=report.details,
        created_at=report.created_at.astimezone(UTC), resolved_at=_utc(report.resolved_at),
        review=ReportedReview(id=str(review.id), rating=review.rating, body=review.body, status=review.status,
                              product_id=str(review.product_id), product_name=product_name),
    )


def list_review_reports(session: Session, status: str | None, limit: int, before_id: int | None) -> ReviewReportPage:
    query = (select(ReviewReport, Review, Product.name).join(Review, Review.id == ReviewReport.review_id)
             .join(Product, Product.id == Review.product_id))
    if status is not None:
        query = query.where(ReviewReport.status == status)
    if before_id is not None:
        query = query.where(ReviewReport.id < before_id)
    rows = session.execute(query.order_by(ReviewReport.id.desc()).limit(limit + 1)).all()
    items = [_review_report_view(*row) for row in rows[:limit]]
    return ReviewReportPage(items=items, next_before_report_id=items[-1].id if len(rows) > limit else None)


def resolve_review_report(session: Session, admin: CurrentUser, report_id: int,
                          body: ReviewDecision) -> ReviewReportOut:
    report = session.get(ReviewReport, report_id, with_for_update=True)
    if report is None:
        raise HTTPException(404, "Report not found")
    review = session.get(Review, report.review_id, with_for_update=True)
    if report.status == "open":
        now = _now(session)
        if body.decision == "remove":
            if review.status == "published":
                review.status = "removed_by_admin"
                review.version += 1
                review.updated_at = now
            # Removing the review settles every open report about it.
            for other in session.scalars(select(ReviewReport).where(ReviewReport.review_id == review.id,
                                                                    ReviewReport.status == "open")
                                         .with_for_update()):
                other.status, other.resolved_at, other.resolved_by = "removed", now, admin.user_id
        else:
            report.status, report.resolved_at, report.resolved_by = "retained", now, admin.user_id
        record_audit(session, admin.user_id, f"review_report.{body.decision}", "review_report", report.id,
                     review_id=review.id)
    elif (report.status == "removed") != (body.decision == "remove"):
        raise conflict("report_already_resolved", "This report already has a different decision.")
    session.flush()
    product_name = session.execute(select(Product.name).where(Product.id == review.product_id)).scalar_one()
    result = _review_report_view(report, review, product_name)
    session.commit()
    return result


def _product_report_view(report: ProductReport, product: Product, shop_name: str) -> ProductReportOut:
    return ProductReportOut(
        id=str(report.id), status=report.status, reason=report.reason, details=report.details,
        created_at=report.created_at.astimezone(UTC), resolved_at=_utc(report.resolved_at),
        product=ReportedProduct(id=str(product.id), name=product.name, status=product.status, shop_name=shop_name,
                                unit_price_vnd=str(product.unit_price)),
    )


def list_product_reports(session: Session, status: str | None, limit: int,
                         before_id: int | None) -> ProductReportPage:
    query = (select(ProductReport, Product, Shop.name).join(Product, Product.id == ProductReport.product_id)
             .join(Shop, Shop.id == Product.shop_id))
    if status is not None:
        query = query.where(ProductReport.status == status)
    if before_id is not None:
        query = query.where(ProductReport.id < before_id)
    rows = session.execute(query.order_by(ProductReport.id.desc()).limit(limit + 1)).all()
    items = [_product_report_view(*row) for row in rows[:limit]]
    return ProductReportPage(items=items, next_before_report_id=items[-1].id if len(rows) > limit else None)


def resolve_product_report(session: Session, admin: CurrentUser, report_id: int,
                           body: ProductDecision) -> ProductReportOut:
    report = session.get(ProductReport, report_id, with_for_update=True)
    if report is None:
        raise HTTPException(404, "Report not found")
    product = management.lock_product(session, report.product_id)
    if report.status == "open":
        now = _now(session)
        if body.decision == "withdraw":
            # Same withdrawal behavior as the seller, plus a moderation hold (SPEC-22).
            management.withdraw_product(session, product, moderated=True)
            for other in session.scalars(select(ProductReport).where(ProductReport.product_id == product.id,
                                                                     ProductReport.status == "open")
                                         .with_for_update()):
                other.status, other.resolved_at, other.resolved_by = "withdrawn", now, admin.user_id
        else:
            report.status, report.resolved_at, report.resolved_by = "retained", now, admin.user_id
        record_audit(session, admin.user_id, f"product_report.{body.decision}", "product_report", report.id,
                     product_id=product.id)
    elif (report.status == "withdrawn") != (body.decision == "withdraw"):
        raise conflict("report_already_resolved", "This report already has a different decision.")
    session.flush()
    shop_name = session.execute(select(Shop.name).where(Shop.id == product.shop_id)).scalar_one()
    result = _product_report_view(report, product, shop_name)
    session.commit()
    return result


def restore_product(session: Session, admin: CurrentUser, product_id: int) -> None:
    """Lift a moderation hold. The listing stays withdrawn until its seller republishes it."""
    product = management.lock_product(session, product_id)
    if product is None:
        raise HTTPException(404, "Product not found")
    if product.moderated_at is not None:
        product.moderated_at = None
        record_audit(session, admin.user_id, "product.moderation_lifted", "product", product.id)
    session.commit()


# Operations -------------------------------------------------------------------------------------

# Alert thresholds; see docs/course/08-API-Lifecycle.md §4.
OUTBOX_AGE_ALERT_SECONDS = 60
ERROR_RATE_ALERT = 0.01
ERROR_RATE_MIN_REQUESTS = 20


def system_status(session: Session) -> SystemStatus:
    pending, oldest, retried = session.execute(
        select(func.count(), func.extract("epoch", func.clock_timestamp() - func.min(OutboxEvent.occurred_at)),
               func.count().filter(OutboxEvent.publish_attempts > 0))
        .where(OutboxEvent.published_at.is_(None))
    ).one()
    open_reviews = session.scalar(select(func.count()).where(ReviewReport.status == "open"))
    open_products = session.scalar(select(func.count()).where(ProductReport.status == "open"))
    session.rollback()  # Release the connection before the network probes below.
    outbox = OutboxStatus(pending=pending, oldest_pending_age_seconds=round(float(oldest), 1) if oldest else None,
                          retried_pending=retried)
    routes = [RouteMetrics(**item) for item in observability.snapshot()]
    search = dependencies_health.probe_search_service()
    broker, depths = dependencies_health.probe_broker()
    dependencies = [DependencyStatus(name=probe.name, status=probe.status, detail=probe.detail)
                    for probe in (search, broker)]
    queues = [QueueStatus(name=depth.name, messages=depth.messages, dead_letter=depth.dead_letter) for depth in depths]
    circuits = [CircuitStatus(**vars(breaker.snapshot())) for breaker in circuit_breaker.REGISTRY.values()]
    return SystemStatus(
        database="ok", outbox=outbox, open_review_reports=open_reviews, open_product_reports=open_products,
        routes=routes, dependencies=dependencies, queues=queues, circuits=circuits,
        alerts=build_alerts(outbox, routes, dependencies, queues, circuits),
    )


def build_alerts(outbox: OutboxStatus, routes: list[RouteMetrics], dependencies: list[DependencyStatus],
                 queues: list[QueueStatus], circuits: list[CircuitStatus]) -> list[Alert]:
    alerts = [
        Alert(severity="critical" if dependency.status == "down" else "warning", code=f"{dependency.name}_{dependency.status}",
              message=f"{dependency.name} is {dependency.status}: {dependency.detail}")
        for dependency in dependencies if dependency.status != "ok"
    ]
    alerts += [Alert(severity="critical", code="circuit_open",
                     message=f"Circuit {circuit.name} is open; calls fail fast for {circuit.retry_after_seconds} s.")
               for circuit in circuits if circuit.state == "open"]
    if outbox.oldest_pending_age_seconds is not None and outbox.oldest_pending_age_seconds > OUTBOX_AGE_ALERT_SECONDS:
        alerts.append(Alert(severity="critical", code="outbox_backlog",
                            message=f"The oldest unpublished event is {outbox.oldest_pending_age_seconds:.0f} s old. "
                                    "Check the relay and RabbitMQ."))
    alerts += [Alert(severity="warning", code="dead_letters",
                     message=f"{queue.messages} event(s) in {queue.name}. Fix the cause, then run "
                             "scripts.replay_dead_letters.")
               for queue in queues if queue.dead_letter and queue.messages > 0]
    for route in routes:
        if route.requests >= ERROR_RATE_MIN_REQUESTS and route.server_errors / route.requests >= ERROR_RATE_ALERT:
            alerts.append(Alert(severity="critical", code="server_error_rate",
                                message=f"{route.route}: {route.server_errors}/{route.requests} responses were 5xx."))
    return alerts