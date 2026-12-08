import unicodedata

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from backend.commerce.catalog.models import Category

from .embeddings import MODEL_VERSION, TextEncoder, normalize_vectors
from .models import SearchPhrase, SearchPhraseEmbedding


def normalize_phrase(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def cache_query_embeddings(session: Session, vectors: dict[int, list[float]]) -> None:
    if vectors:
        session.execute(insert(SearchPhraseEmbedding).values([
            {"phrase_id": phrase_id, "model_version": MODEL_VERSION, "embedding": vector}
            for phrase_id, vector in sorted(vectors.items())
        ]).on_conflict_do_nothing())


def pending_category_phrases(sessions: sessionmaker[Session]) -> list[str]:
    with sessions() as session:
        phrases = {normalize_phrase(name) for name in session.scalars(select(Category.name))}
        phrases = {phrase for phrase in phrases if 1 <= len(phrase) <= 200}
        ready = session.scalars(select(SearchPhrase.normalized_phrase).join(
            SearchPhraseEmbedding, SearchPhraseEmbedding.phrase_id == SearchPhrase.id,
        ).where(SearchPhrase.normalized_phrase.in_(phrases), SearchPhraseEmbedding.model_version == MODEL_VERSION))
        return sorted(phrases.difference(ready))


def store_category_phrases(sessions: sessionmaker[Session], encoder: TextEncoder, phrases: list[str]) -> None:
    for start in range(0, len(phrases), 32):
        batch = phrases[start:start + 32]
        rows = normalize_vectors(encoder.encode(batch))
        if len(rows) != len(batch):
            raise ValueError("MiniLM returned the wrong number of category vectors")
        vectors = dict(zip(batch, rows.tolist(), strict=True))
        with sessions.begin() as session:
            session.execute(insert(SearchPhrase).values([
                {"normalized_phrase": phrase} for phrase in batch
            ]).on_conflict_do_nothing(index_elements=[SearchPhrase.normalized_phrase]))
            stored = session.execute(select(SearchPhrase.id, SearchPhrase.normalized_phrase).where(
                SearchPhrase.normalized_phrase.in_(batch),
            ))
            cache_query_embeddings(session, {phrase_id: vectors[phrase] for phrase_id, phrase in stored})
