from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import delete, func, or_, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from backend.commerce.catalog.models import Product, ProductImage
from backend.discovery.homepage.profiles import unit_vector
from backend.discovery.search.embeddings import input_hash

from .image_embeddings import IMAGE_DIMENSIONS, IMAGE_MODEL_VERSION
from .models import ProductImageEmbedding, ProductImageEmbeddingJob

RETRY_DELAY_SECONDS = (30, 60, 120, 240)
MAX_ATTEMPTS = len(RETRY_DELAY_SECONDS) + 1
LEASE_DURATION = timedelta(minutes=2)


@dataclass(frozen=True)
class ImageClaim:
    product_id: int
    image_id: int
    input_hash: str
    token: UUID
    url: str


def primary_image(session: Session, product: Product | None) -> ProductImage | None:
    if product is None or product.status != "active":
        return None
    return session.scalar(select(ProductImage).where(
        ProductImage.product_id == product.id, ProductImage.position == 0,
    ).with_for_update(read=True))


def reconcile_product(session: Session, product_id: int, now: datetime, *, retry_failed: bool = False) -> bool:
    product = session.get(Product, product_id, with_for_update=True)
    image = primary_image(session, product)
    job = ProductImageEmbeddingJob
    key = (job.product_id == product_id, job.model_version == IMAGE_MODEL_VERSION)
    if image is None:
        session.execute(delete(job).where(*key))
        return False
    digest = input_hash(image.url)
    existing = session.get(ProductImageEmbedding, (image.id, IMAGE_MODEL_VERSION))
    if (existing is not None and existing.input_hash == digest
            and unit_vector(existing.embedding, dimensions=IMAGE_DIMENSIONS) is not None):
        session.execute(delete(job).where(*key))
        return False

    pending = insert(job).values(product_id=product_id, model_version=IMAGE_MODEL_VERSION,
                                 image_id=image.id, input_hash=digest, next_attempt_at=now)
    changes = tuple_(job.image_id, job.input_hash).is_distinct_from(tuple_(pending.excluded.image_id, pending.excluded.input_hash))
    if retry_failed:
        changes = or_(changes, job.next_attempt_at.is_(None))
    return session.scalar(pending.on_conflict_do_update(
        index_elements=[job.product_id, job.model_version],
        set_={"image_id": image.id, "input_hash": digest, "next_attempt_at": now, "attempts": 0,
              "lease_token": None, "lease_expires_at": None, "failure_reason": None},
        where=changes,
    ).returning(job.product_id)) is not None


def backfill_image_jobs(sessions: sessionmaker[Session], *, retry_failed: bool = False) -> int:
    with sessions() as session:
        product_ids = session.scalars(select(Product.id).order_by(Product.id)).all()
    count = 0
    for start in range(0, len(product_ids), 32):
        with sessions.begin() as session:
            now = datetime.now(UTC)
            for product_id in product_ids[start:start + 32]:
                count += reconcile_product(session, product_id, now, retry_failed=retry_failed)
    return count


def claim_image_job(session: Session, now: datetime) -> ImageClaim | None:
    job = ProductImageEmbeddingJob
    pending = session.scalar(select(job).where(
        job.model_version == IMAGE_MODEL_VERSION, job.next_attempt_at <= now,
        or_(job.lease_expires_at.is_(None), job.lease_expires_at <= now),
    ).order_by(job.next_attempt_at, job.product_id).limit(1).with_for_update(skip_locked=True))
    if pending is None:
        return None
    if pending.attempts >= MAX_ATTEMPTS:
        pending.next_attempt_at = pending.lease_token = pending.lease_expires_at = None
        pending.failure_reason = "lease_expired"
        return None
    image = session.get(ProductImage, pending.image_id)
    if image is None or image.position != 0 or pending.input_hash != input_hash(image.url):
        session.delete(pending)
        return None
    token = uuid4()
    pending.attempts += 1
    pending.lease_token = token
    pending.lease_expires_at = now + LEASE_DURATION
    return ImageClaim(pending.product_id, pending.image_id, pending.input_hash, token, image.url)


def finish_image_job(session: Session, claim: ImageClaim, now: datetime, *, vector: list[float] | None = None,
                     failure: str | None = None, permanent: bool = False) -> bool:
    # Reconciliation and completion lock the product, image, and job in that order.
    product = session.get(Product, claim.product_id, with_for_update=True)
    image = primary_image(session, product)
    pending = session.get(ProductImageEmbeddingJob, (claim.product_id, IMAGE_MODEL_VERSION), with_for_update=True)
    if pending is None or pending.lease_token != claim.token or pending.lease_expires_at is None:
        return False
    now = max(now, session.scalar(select(func.clock_timestamp())))
    if pending.lease_expires_at <= now:
        return False
    if image is None or image.id != claim.image_id or input_hash(image.url) != claim.input_hash:
        session.delete(pending)
        return False

    if failure is None:
        normalized = unit_vector(vector, dimensions=IMAGE_DIMENSIONS)
        if normalized is None:
            raise ValueError("Invalid CLIP vector")
        embedding = ProductImageEmbedding
        values = {"input_hash": claim.input_hash, "embedding": normalized.tolist()}
        session.execute(insert(embedding).values(image_id=claim.image_id, model_version=IMAGE_MODEL_VERSION, **values)
                        .on_conflict_do_update(index_elements=[embedding.image_id, embedding.model_version], set_=values))
        session.delete(pending)
    else:
        pending.lease_token = pending.lease_expires_at = None
        pending.failure_reason = failure
        pending.next_attempt_at = (None if permanent or pending.attempts >= MAX_ATTEMPTS else
                                   now + timedelta(seconds=RETRY_DELAY_SECONDS[pending.attempts - 1]))
    return True
