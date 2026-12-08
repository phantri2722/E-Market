from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Product
from backend.discovery.search.events import CategoryChange, ProductChange
from backend.discovery.search.models import ProcessedEvent
from backend.messaging.rabbitmq import BINDINGS, LISTING_KEYS, PRODUCT_PAGE_QUEUE, EventEnvelope

from .image_jobs import reconcile_product


def apply_product_page_event(session: Session, event: EventEnvelope) -> bool:
    if event.schema_version != 1 or event.routing_key not in BINDINGS[PRODUCT_PAGE_QUEUE]:
        raise ValueError("Unsupported product-page event")
    receipt = session.scalar(insert(ProcessedEvent)
        .values(consumer=PRODUCT_PAGE_QUEUE, event_id=event.event_id)
        .on_conflict_do_nothing()
        .returning(ProcessedEvent.event_id))
    if receipt is None:
        return False
    if event.routing_key in LISTING_KEYS:
        change = ProductChange.model_validate(event.payload)
        version = session.scalar(select(Product.version).where(Product.id == change.product_id))
        if version is None or version < change.source_version:
            raise ValueError("Catalog source version is unavailable")
        reconcile_product(session, change.product_id, datetime.now(UTC))
    else:
        CategoryChange.model_validate(event.payload)
    return True
