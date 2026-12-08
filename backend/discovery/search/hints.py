from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Category, Inventory, Product
from backend.discovery.homepage.profile_queries import load_current_interest
from backend.discovery.homepage.profiles import unit_vector

from .embeddings import MODEL_VERSION
from .models import DailySearchPhraseCount, SearchPhrase, SearchPhraseEmbedding
from .phrase_embeddings import normalize_phrase


def select_category_hint(session: Session, buyer_id: int, now: datetime) -> str | None:
    interest = load_current_interest(session, buyer_id, now)
    if interest is None:
        return None

    stocked_categories = select(Product.category_id).join(Inventory).where(
        Product.status == "active", Inventory.quantity > 0,
    )
    categories = [
        (category_id, name, normalize_phrase(name))
        for category_id, name in session.execute(select(Category.id, Category.name).where(
            Category.id.in_(stocked_categories),
        ))
    ]
    if not categories:
        return None

    today = now.astimezone(UTC).date()
    popularity = (
        select(func.coalesce(func.sum(DailySearchPhraseCount.submissions), 0))
        .where(DailySearchPhraseCount.phrase_id == SearchPhrase.id,
               DailySearchPhraseCount.utc_day.between(today - timedelta(days=29), today))
        .correlate(SearchPhrase).scalar_subquery()
    )
    phrases = {phrase for _, _, phrase in categories}
    rows = session.execute(select(
        SearchPhrase.normalized_phrase, SearchPhraseEmbedding.embedding, popularity,
    ).join(SearchPhraseEmbedding, SearchPhraseEmbedding.phrase_id == SearchPhrase.id).where(
        SearchPhrase.normalized_phrase.in_(phrases), SearchPhraseEmbedding.model_version == MODEL_VERSION,
    ))
    relevance = {}
    for phrase, embedding, count in rows:
        candidate = unit_vector(embedding)
        if candidate is not None:
            similarity = float(candidate @ interest)
            if similarity > 0:
                relevance[phrase] = (-similarity, -count)

    best = min(
        (category for category in categories if category[2] in relevance),
        key=lambda category: (*relevance[category[2]], category[0]),
        default=None,
    )
    return best[1] if best else None
