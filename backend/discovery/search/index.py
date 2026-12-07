from threading import Lock
from time import monotonic

from sqlalchemy import delete, insert, select, true
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.exc import OperationalError, TimeoutError
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Category, Product

from .bm25 import BM25Index
from .models import SearchDocument, SearchIndexState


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
        self._index: BM25Index | None = None
        self._generation: int | None = None
        self._next_check = 0.0
        self._lock = Lock()

    def get(self, session: Session) -> BM25Index | None:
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
                    # A single statement reads both the generation and its documents consistently.
                    rows = session.execute(
                        select(
                            SearchIndexState.generation, SearchDocument.product_id, SearchDocument.title,
                            SearchDocument.category_name, SearchDocument.brand, SearchDocument.description,
                        ).outerjoin(SearchDocument, true()).where(SearchIndexState.id == 1)
                    ).all()
                    if rows:
                        self._index = BM25Index(
                            (product_id, " ".join(field for field in fields if field))
                            for _, product_id, *fields in rows if product_id is not None
                        )
                        self._generation = rows[0].generation
            except (OperationalError, TimeoutError):
                if self._index is None:
                    raise
                session.rollback()
            self._next_check = now + 1
            return self._index
        finally:
            self._lock.release()
