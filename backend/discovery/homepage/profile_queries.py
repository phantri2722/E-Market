from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

import numpy as np
from sqlalchemy import and_, func, or_, select, union, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.commerce.accounts.models import User
from backend.commerce.catalog.models import Category, Product
from backend.commerce.orders.models import Checkout, Payment, ShopOrder
from backend.discovery.search.embeddings import MODEL_VERSION
from backend.discovery.search.models import ProductTextEmbedding, SearchIndexState, SearchPhrase, SearchPhraseEmbedding, SearchSubmission

from .models import OrderProductContribution, ProductActivity, ShopperProfile
from .profiles import Evidence, InterestVector, WINDOW, current_product_vector, unit_vector


def load_current_interest(session: Session, buyer_id: int, now: datetime) -> np.ndarray | None:
    profile = session.get(ShopperProfile, buyer_id)
    if (profile and profile.text_model_version == MODEL_VERSION and not profile.needs_revalidation
            and profile.valid_until is not None and profile.valid_until > now):
        return unit_vector(profile.interest_embedding)
    return None


def request_profile_refresh(session: Session, shopper_id: int, *, invalidate: bool = False) -> None:
    profile = ShopperProfile
    stamp = func.clock_timestamp()
    stmt = insert(profile).values(shopper_id=shopper_id, next_refresh_at=stamp, needs_revalidation=invalidate)
    session.execute(stmt.on_conflict_do_update(index_elements=[profile.shopper_id], set_={
        "requested_revision": profile.requested_revision + 1,
        "next_refresh_at": stamp,
        "needs_revalidation": or_(profile.needs_revalidation, stmt.excluded.needs_revalidation),
    }))


def embedding_generation():
    return func.coalesce(select(SearchIndexState.generation).where(SearchIndexState.id == 1).scalar_subquery(), 0)


def due_profile_ids(session: Session, now: datetime, limit: int = 16) -> list[int]:
    profile = ShopperProfile
    due = or_(profile.next_refresh_at <= now, profile.source_embedding_generation != embedding_generation(),
              profile.text_model_version.is_distinct_from(MODEL_VERSION))
    return list(session.scalars(select(profile.shopper_id).where(due)
                                .order_by(profile.next_refresh_at.asc().nulls_last(), profile.shopper_id).limit(limit)))


def _window(now: datetime) -> tuple[datetime, datetime]:
    today = now.astimezone(UTC).date()
    return (datetime.combine(today - timedelta(days=WINDOW - 1), time.min, UTC),
            datetime.combine(today + timedelta(days=1), time.min, UTC))


def initialize_profiles(session: Session, now: datetime) -> None:
    start, end = _window(now)
    activity = select(ProductActivity.shopper_id.label("id")).where(ProductActivity.occurred_at >= start,
                                                                      ProductActivity.occurred_at < end)
    searches = select(SearchSubmission.shopper_id).where(SearchSubmission.occurred_at >= start,
                                                         SearchSubmission.occurred_at < end)
    paid = select(Checkout.buyer_id).join(Payment, Payment.checkout_id == Checkout.id).where(
        Payment.paid_at >= start, Payment.paid_at < end,
    )
    shoppers = union(activity, searches, paid).subquery()
    session.execute(insert(ShopperProfile).from_select(["shopper_id"], select(User.id).join(
        shoppers, User.id == shoppers.c.id,
    ).where(User.role == "buyer").order_by(User.id)).on_conflict_do_nothing())


@dataclass(frozen=True)
class ProfileInputs:
    revision: int
    calculated_at: datetime | None
    generation: int
    evidence: Evidence
    product_vectors: dict[int, list[float]]
    phrase_vectors: dict[int, list[float]]
    uncached_phrases: dict[int, str]


def load_profile_inputs(session: Session, shopper_id: int, now: datetime) -> ProfileInputs:
    profile = session.get(ShopperProfile, shopper_id)
    generation = session.execute(select(embedding_generation())).scalar_one()
    start, end = _window(now)
    evidence = Evidence(set(), set(), {}, set())
    for product_id, action, occurred_at in session.execute(select(
        ProductActivity.product_id, ProductActivity.action, ProductActivity.occurred_at,
    ).where(ProductActivity.shopper_id == shopper_id, ProductActivity.occurred_at >= start,
            ProductActivity.occurred_at < end)):
        target = evidence.views if action == "view" else evidence.cart_adds
        target.add((product_id, occurred_at.astimezone(UTC).date()))

    for order_id, product_id, paid_at in session.execute(select(
        OrderProductContribution.shop_order_id, OrderProductContribution.product_id, Payment.paid_at,
    ).select_from(OrderProductContribution).join(ShopOrder, ShopOrder.id == OrderProductContribution.shop_order_id)
     .join(Checkout, Checkout.id == ShopOrder.checkout_id).join(Payment, Payment.checkout_id == Checkout.id)
     .where(Checkout.buyer_id == shopper_id, ShopOrder.status.in_(("paid", "shipping", "completed")),
            Payment.paid_at >= start, Payment.paid_at < end)):
        evidence.orders.setdefault((order_id, paid_at.astimezone(UTC).date()), set()).add(product_id)

    product_ids = {product for product, _ in evidence.views | evidence.cart_adds}
    product_ids.update(product for ids in evidence.orders.values() for product in ids)
    shared = ProductTextEmbedding
    products = {}
    for product, category_name, digest, value in session.execute(select(Product, Category.name, shared.input_hash, shared.embedding)
        .select_from(Product).join(Category, Category.id == Product.category_id).join(shared, shared.product_id == Product.id)
        .where(Product.id.in_(product_ids), shared.model_version == MODEL_VERSION)):
        vector = current_product_vector(product, category_name, digest, value)
        if vector is not None:
            products[product.id] = vector.tolist()
    phrases = {}
    uncached = {}
    for phrase_id, occurred_at, text, vector in session.execute(select(
        SearchSubmission.phrase_id, SearchSubmission.occurred_at, SearchPhrase.normalized_phrase,
        SearchPhraseEmbedding.embedding,
    ).select_from(SearchSubmission).join(SearchPhrase, SearchPhrase.id == SearchSubmission.phrase_id)
     .outerjoin(SearchPhraseEmbedding, and_(SearchPhraseEmbedding.phrase_id == SearchPhrase.id,
                                           SearchPhraseEmbedding.model_version == MODEL_VERSION))
     .where(SearchSubmission.shopper_id == shopper_id, SearchSubmission.occurred_at >= start,
            SearchSubmission.occurred_at < end).order_by(SearchSubmission.occurred_at.desc(), SearchPhrase.id)):
        evidence.searches.add((phrase_id, occurred_at.astimezone(UTC).date()))
        if vector is None:
            uncached[phrase_id] = text
        else:
            phrases[phrase_id] = vector
    return ProfileInputs(profile.requested_revision, profile.calculated_at, generation, evidence, products, phrases, uncached)


def publish_profile(session: Session, shopper_id: int, source: ProfileInputs, result: InterestVector | None,
                    built_at: datetime, retry: bool) -> bool:
    profile = ShopperProfile
    current_generation = session.scalar(select(SearchIndexState.generation).where(SearchIndexState.id == 1)
                                        .with_for_update(read=True)) or 0
    if current_generation != source.generation:
        return False
    expires = result.valid_until if result else None
    due = built_at + timedelta(seconds=15) if retry else expires
    if expires is not None and due is not None:
        due = min(expires, due)
    updated = session.scalar(update(profile).where(
        profile.shopper_id == shopper_id, profile.requested_revision == source.revision,
        profile.calculated_at.is_not_distinct_from(source.calculated_at),
    ).values(text_model_version=MODEL_VERSION, interest_embedding=result.embedding if result else None,
             calculated_at=built_at, valid_until=expires, source_embedding_generation=source.generation,
             built_revision=source.revision, needs_revalidation=False, next_refresh_at=due)
      .returning(profile.shopper_id))
    return updated is not None
