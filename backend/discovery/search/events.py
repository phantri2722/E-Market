from datetime import UTC
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Category, Product
from backend.messaging.rabbitmq import BINDINGS, LISTING_KEYS, SEARCH_QUEUE, EventEnvelope

from .index import lock_index_generation, project_documents
from .models import DailySearchPhraseCount, ProcessedEvent, SearchSubmission

PositiveInt = Annotated[int, Field(strict=True, gt=0, le=9_223_372_036_854_775_807)]


class ProductChange(BaseModel):
    product_id: PositiveInt
    source_version: PositiveInt


class CategoryChange(BaseModel):
    category_id: PositiveInt
    source_version: PositiveInt


class SearchSubmitted(BaseModel):
    submission_id: UUID


def apply_search_event(session: Session, event: EventEnvelope) -> bool:
    if event.schema_version != 1 or event.routing_key not in BINDINGS[SEARCH_QUEUE]:
        raise ValueError("Unsupported search event")

    receipt = session.scalar(insert(ProcessedEvent)
        .values(consumer=SEARCH_QUEUE, event_id=event.event_id)
        .on_conflict_do_nothing()
        .returning(ProcessedEvent.event_id))
    if receipt is None:
        return False

    if event.routing_key == "search.submitted":
        payload = SearchSubmitted.model_validate(event.payload)
        submission = session.get(SearchSubmission, payload.submission_id)
        if submission is None:
            raise ValueError("Search submission is missing")
        count = insert(DailySearchPhraseCount).values(
            phrase_id=submission.phrase_id, utc_day=submission.occurred_at.astimezone(UTC).date(), submissions=1,
        )
        session.execute(count.on_conflict_do_update(
            index_elements=[DailySearchPhraseCount.phrase_id, DailySearchPhraseCount.utc_day],
            set_={"submissions": DailySearchPhraseCount.submissions + 1},
        ))
        return True

    state = lock_index_generation(session)
    if event.routing_key in LISTING_KEYS:
        product = ProductChange.model_validate(event.payload)
        current_version = session.scalar(select(Product.version).where(Product.id == product.product_id))
        source_version = product.source_version
        scope = Product.id == product.product_id
    else:
        category = CategoryChange.model_validate(event.payload)
        current_version = session.scalar(select(Category.version).where(Category.id == category.category_id))
        source_version = category.source_version
        scope = Product.category_id == category.category_id

    # Older events still reconcile the current catalog. An event ahead of the source
    # must be retried instead of recording a successful receipt for stale data.
    if current_version is None or current_version < source_version:
        raise ValueError("Catalog source version is unavailable")
    if project_documents(session, scope):
        state.generation += 1
    return True
