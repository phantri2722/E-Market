from threading import Lock
from time import monotonic

import numpy as np
from sqlalchemy import and_, delete, insert, literal, select, true
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.exc import OperationalError, ProgrammingError, TimeoutError
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Category, Product

from .bm25 import BM25Index, tokenize
from .embeddings import DIMENSIONS, MODEL_VERSION, embedding_text, input_hash
from .models import ProductTextEmbedding, SearchDocument, SearchIndexState
from .ranking import SearchSnapshot


def rebuild_search_index(session: Session) -> int:
    # Lock the generation row before replacing the projection.
    generation = session.scalar(
        postgres_insert(SearchIndexState)
        .values(id=1, generation=1)
        .on_conflict_do_update(
            index_elements=[SearchIndexState.id],
            set_={"generation": SearchIndexState.generation + 1},
        )
        .returning(SearchIndexState.generation)
    )
    session.execute(delete(SearchDocument))
    session.execute(
        insert(SearchDocument).from_select(
            ["product_id", "title", "category_name", "brand", "description", "product_version", "category_version"],
            select(
                Product.id, Product.name, Category.name, Product.brand,
                Product.description, Product.version, Category.version,
            ).join(Product.category).where(Product.status == "active"),
        )
    )
    return generation


class SearchIndex:
    def __init__(self) -> None:
        self._index: SearchSnapshot | None = None
        self._generation: int | None = None
        self._next_check = 0.0
        self._lock = Lock()

    def get(self, session: Session) -> SearchSnapshot | None:
        current = self._index
        if current is not None and monotonic() < self._next_check:
            return current
        if not self._lock.acquire(blocking=current is None):
            return current
        try:
            now = monotonic()
            if now < self._next_check and self._index is not None:
                return self._index
            try:
                generation = session.get(SearchIndexState, 1)
                if generation is not None and generation.generation != self._generation:
                    snapshot = load_snapshot(session)
                    if snapshot is not None:
                        self._generation, self._index = snapshot
            except (OperationalError, TimeoutError):
                if self._index is None:
                    raise
                session.rollback()
            self._next_check = now + 1
            return self._index
        finally:
            self._lock.release()


def load_snapshot(session: Session) -> tuple[int, SearchSnapshot] | None:
    # Read the generation, lexical documents, and vectors in the same database snapshot.
    documents = select(
        SearchIndexState.generation, SearchDocument.product_id, SearchDocument.title,
        SearchDocument.category_name, SearchDocument.brand, SearchDocument.description,
    ).select_from(SearchIndexState).outerjoin(SearchDocument, true()).where(SearchIndexState.id == 1)
    try:
        rows = session.execute(
            documents.add_columns(ProductTextEmbedding.input_hash, ProductTextEmbedding.embedding)
            .outerjoin(ProductTextEmbedding, and_(
                SearchDocument.product_id == ProductTextEmbedding.product_id,
                ProductTextEmbedding.model_version == MODEL_VERSION,
            ))
        ).all()
    except ProgrammingError as exc:
        if getattr(exc.orig, "sqlstate", None) != "42P01":
            raise
        # A Phase 1 database can continue to serve BM25 during the schema upgrade.
        session.rollback()
        rows = session.execute(
            documents.add_columns(literal(None).label("input_hash"), literal(None).label("embedding"))
        ).all()
    if not rows:
        return None

    keyword_documents = []
    title_words = {}
    semantic_ids = []
    semantic_vectors = []
    for row in rows:
        if row.product_id is None:
            continue
        fields = (row.title, row.category_name, row.brand, row.description)
        keyword_documents.append((row.product_id, " ".join(field for field in fields if field)))
        title_words[row.product_id] = tuple(tokenize(row.title))
        text = embedding_text(*fields)
        if row.embedding is not None and text is not None and row.input_hash == input_hash(text):
            vector = np.asarray(row.embedding, dtype=np.float32)
            if vector.shape == (DIMENSIONS,) and np.isfinite(vector).all():
                semantic_ids.append(row.product_id)
                semantic_vectors.append(vector)

    vectors = np.asarray(semantic_vectors, dtype=np.float32).reshape(-1, DIMENSIONS)
    vectors.flags.writeable = False
    return rows[0].generation, SearchSnapshot(
        BM25Index(keyword_documents), tuple(semantic_ids), vectors, title_words,
    )
