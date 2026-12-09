import logging
from threading import Lock
from time import monotonic

import numpy as np
from sqlalchemy import and_, literal, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError, ProgrammingError, TimeoutError
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Category, Product

from .bm25 import BM25Index, tokenize
from .embeddings import DIMENSIONS, MODEL_VERSION, embedding_text, input_hash
from .models import ProductTextEmbedding, SearchDocument, SearchIndexState
from .ranking import SearchSnapshot

logger = logging.getLogger(__name__)


def lock_index_generation(session: Session) -> SearchIndexState:
    session.execute(
        insert(SearchIndexState)
        .values(id=1, generation=1)
        .on_conflict_do_nothing(index_elements=[SearchIndexState.id])
    )
    state = session.get(SearchIndexState, 1, with_for_update=True)
    assert state is not None
    return state


def project_documents(session: Session, *criteria) -> int:
    # All writers hold the generation row first. Lock source rows through the upsert
    # so product and category versions cannot change between the read and the write.
    columns = ("title", "category_name", "brand", "description", "product_version", "category_version", "active")
    source = (
        select(
            Product.id, Product.name, Category.name, Product.brand, Product.description,
            Product.version, Category.version, Product.status == "active",
        )
        .join(Product.category)
        .where(*criteria)
        .order_by(Product.id)
        .with_for_update(read=True, of=(Product, Category))
    )
    change = insert(SearchDocument).from_select(("product_id", *columns), source)
    table = SearchDocument.__table__
    return session.execute(change.on_conflict_do_update(
        index_elements=[SearchDocument.product_id],
        set_={name: change.excluded[name] for name in columns},
        where=tuple_(*(table.c[name] for name in columns)).is_distinct_from(
            tuple_(*(change.excluded[name] for name in columns)),
        ),
    )).rowcount


def rebuild_search_index(session: Session) -> int:
    state = lock_index_generation(session)
    project_documents(session)
    # An explicit rebuild also refreshes any read process holding an older snapshot.
    state.generation += 1
    return state.generation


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
                    started = monotonic()
                    snapshot = load_snapshot(session)
                    if snapshot is not None:
                        self._generation, self._index = snapshot
                        logger.info(
                            "search_snapshot_loaded generation=%d products=%d vectors=%d rebuild_ms=%.1f",
                            self._generation, len(self._index.title_words), len(self._index.semantic_ids),
                            (monotonic() - started) * 1000,
                        )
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
    ).select_from(SearchIndexState).outerjoin(
        SearchDocument, SearchDocument.active.is_(True),
    ).where(SearchIndexState.id == 1)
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
    titles = {}
    semantic_ids = []
    semantic_vectors = []
    for row in rows:
        if row.product_id is None:
            continue
        fields = (row.title, row.category_name, row.brand, row.description)
        keyword_documents.append((row.product_id, " ".join(field for field in fields if field)))
        title_words[row.product_id] = tuple(tokenize(row.title))
        titles[row.product_id] = row.title
        text = embedding_text(*fields)
        if row.embedding is not None and text is not None and row.input_hash == input_hash(text):
            vector = np.asarray(row.embedding, dtype=np.float32)
            if vector.shape == (DIMENSIONS,) and np.isfinite(vector).all():
                semantic_ids.append(row.product_id)
                semantic_vectors.append(vector)

    vectors = np.asarray(semantic_vectors, dtype=np.float32).reshape(-1, DIMENSIONS)
    vectors.flags.writeable = False
    return rows[0].generation, SearchSnapshot(
        BM25Index(keyword_documents), tuple(semantic_ids), vectors, title_words, titles,
    )
