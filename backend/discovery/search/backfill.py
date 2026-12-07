from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from .embeddings import MODEL_VERSION, TextEncoder, embedding_text, input_hash, normalize_vectors
from .models import ProductTextEmbedding, SearchDocument, SearchIndexState


def document_text(document: SearchDocument) -> str | None:
    return embedding_text(document.title, document.category_name, document.brand, document.description)


def pending_embeddings(sessions: sessionmaker[Session]) -> list[tuple[int, str, str]]:
    with sessions() as session:
        rows = session.execute(
            select(SearchDocument, ProductTextEmbedding.input_hash)
            .outerjoin(ProductTextEmbedding, and_(
                SearchDocument.product_id == ProductTextEmbedding.product_id,
                ProductTextEmbedding.model_version == MODEL_VERSION,
            ))
            .where(SearchDocument.active.is_(True))
            .order_by(SearchDocument.product_id)
        )
        pending = []
        for document, stored_hash in rows:
            text = document_text(document)
            if text is None:
                continue
            digest = input_hash(text)
            if digest != stored_hash:
                pending.append((document.product_id, text, digest))
        return pending


def backfill_embeddings(
    sessions: sessionmaker[Session],
    encoder: TextEncoder,
    *,
    batch_size: int = 32,
) -> int:
    return store_embeddings(sessions, encoder, pending_embeddings(sessions), batch_size=batch_size)


def store_embeddings(
    sessions: sessionmaker[Session],
    encoder: TextEncoder,
    pending: list[tuple[int, str, str]],
    *,
    batch_size: int = 32,
) -> int:
    written = 0
    for start in range(0, len(pending), batch_size):
        batch = pending[start:start + batch_size]
        vectors = normalize_vectors(encoder.encode([text for _, text, _ in batch]))
        if len(vectors) != len(batch):
            raise ValueError("MiniLM returned a vector count different from its input batch")

        with sessions.begin() as session:
            # Serialize with the projection rebuild, which locks this same row first.
            state = session.get(SearchIndexState, 1, with_for_update=True)
            if state is None:
                raise RuntimeError("Build the keyword search projection before generating embeddings")
            documents = session.scalars(select(SearchDocument).where(
                SearchDocument.product_id.in_([product_id for product_id, _, _ in batch]),
                SearchDocument.active.is_(True),
            ))
            current = {doc.product_id: document_text(doc) for doc in documents}
            values = [
                {"product_id": product_id, "model_version": MODEL_VERSION,
                 "input_hash": digest, "embedding": vector.tolist()}
                for (product_id, text, digest), vector in zip(batch, vectors, strict=True)
                if current.get(product_id) == text
            ]
            if values:
                upsert = insert(ProductTextEmbedding).values(values)
                changed = session.scalars(upsert.on_conflict_do_update(
                    index_elements=[ProductTextEmbedding.product_id, ProductTextEmbedding.model_version],
                    set_={"input_hash": upsert.excluded.input_hash, "embedding": upsert.excluded.embedding},
                    where=ProductTextEmbedding.input_hash != upsert.excluded.input_hash,
                ).returning(ProductTextEmbedding.product_id)).all()
                if changed:
                    state.generation += 1
                    written += len(changed)
    return written
