from threading import Event

import numpy as np
from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from backend.discovery.search.backfill import backfill_embeddings, document_text
from backend.discovery.search.bm25 import BM25Index
from backend.discovery.search.embeddings import BoundedQueryEncoder, DIMENSIONS, MODEL_VERSION, input_hash
from backend.discovery.search.index import load_snapshot, rebuild_search_index
from backend.discovery.search.models import ProductTextEmbedding, SearchDocument
from backend.discovery.search.ranking import SearchSnapshot, reciprocal_rank_fusion


def axis(position):
    vector = np.zeros(DIMENSIONS, dtype=np.float32)
    vector[position] = 1
    return vector


class FakeEncoder:
    def __init__(self):
        self.batches = []

    def encode(self, texts):
        self.batches.append(texts)
        return np.stack([axis(0) for _ in texts])


def test_fusion_deduplicates_and_resolves_equal_scores_by_product_id():
    assert reciprocal_rank_fusion([9, 2, 9, 5], [2, 9, 7]) == [2, 9, 5, 7]


def test_hybrid_ranks_only_eligible_products_and_embeds_only_the_query():
    snapshot = SearchSnapshot(
        keyword=BM25Index([(1, "wireless headphones"), (2, "Bluetooth headset"), (3, "wireless headphones")]),
        semantic_ids=(1, 2, 3),
        vectors=np.stack([axis(1), axis(0), axis(0)]),
    )
    fake = FakeEncoder()
    encoder = BoundedQueryEncoder(lambda: fake, timeout=1)
    try:
        encoder.warm().result(timeout=1)
        assert snapshot.rank("wireless headphones", {1, 2}, encoder) == [1, 2]
        assert fake.batches == [["wireless headphones"]]
        assert snapshot.rank("...", {1, 2}, encoder) == []
    finally:
        encoder.close()


def test_missing_vectors_and_encoder_failure_keep_keyword_order():
    keyword = BM25Index([(1, "hat"), (2, "hat hat"), (3, "hat")])
    snapshot = SearchSnapshot(keyword, (1, 2), np.stack([axis(0), axis(1)]))
    attempts = []

    def fail():
        attempts.append(True)
        raise OSError("Model files unavailable")

    encoder = BoundedQueryEncoder(fail, timeout=1)
    try:
        assert snapshot.rank("hat", {3}, encoder) == [3]
        assert not attempts
        assert isinstance(encoder.warm().exception(timeout=1), OSError)
        assert snapshot.rank("hat", {2, 3}, encoder) == keyword.rank("hat", {2, 3})
        assert attempts == [True]
        assert snapshot.rank("hat", {2, 3}, encoder) == keyword.rank("hat", {2, 3})
        assert attempts == [True]
    finally:
        encoder.close()


def test_timed_out_inference_keeps_the_slot_until_it_finishes():
    started, release, finished = Event(), Event(), Event()
    queries = []

    class SlowEncoder:
        def encode(self, texts):
            queries.extend(texts)
            started.set()
            if not release.wait(timeout=2):
                raise TimeoutError
            finished.set()
            return np.stack([axis(0)])

    keyword = BM25Index([(1, "hat"), (2, "shoe")])
    snapshot = SearchSnapshot(keyword, (1, 2), np.stack([axis(0), axis(1)]))
    encoder = BoundedQueryEncoder(SlowEncoder, timeout=0.05)
    try:
        encoder.warm().result(timeout=1)
        assert snapshot.rank("hat", {1, 2}, encoder) == [1]
        assert started.wait(timeout=1)
        assert snapshot.rank("shoe", {1, 2}, encoder) == [2]
        assert queries == ["hat"]
    finally:
        release.set()
        assert finished.wait(timeout=1)
        encoder.close()


def test_cold_model_load_returns_before_attempting_query_inference():
    loading, release = Event(), Event()
    fake = FakeEncoder()

    def load():
        loading.set()
        assert release.wait(timeout=2)
        return fake

    snapshot = SearchSnapshot(BM25Index([(1, "hat")]), (1, 2), np.stack([axis(1), axis(0)]))
    encoder = BoundedQueryEncoder(load, timeout=1)
    task = encoder.warm()
    try:
        assert loading.wait(timeout=1)
        assert snapshot.rank("hat", {1, 2}, encoder) == [1]
        assert not task.done() and not fake.batches
        release.set()
        task.result(timeout=1)
        assert snapshot.rank("hat", {1, 2}, encoder) == [1, 2]
    finally:
        release.set()
        encoder.close()


def test_backfill_skips_current_vectors_and_excludes_stale_input(catalog):
    _, session = catalog
    rebuild_search_index(session)
    product_ids = list(session.scalars(select(SearchDocument.product_id).order_by(SearchDocument.product_id).limit(2)))
    session.execute(delete(SearchDocument).where(SearchDocument.product_id.not_in(product_ids)))
    session.commit()

    sessions = sessionmaker(bind=session.get_bind(), join_transaction_mode="create_savepoint")
    fake = FakeEncoder()
    assert backfill_embeddings(sessions, fake, batch_size=2) == 2
    assert len(fake.batches[0]) == 2
    assert backfill_embeddings(sessions, fake) == 0
    assert len(fake.batches) == 1
    generation, snapshot = load_snapshot(session)
    assert set(snapshot.semantic_ids) == set(product_ids)

    document = session.get(SearchDocument, product_ids[0])
    document.category_name = "Changed English category"
    text = document_text(document)
    assert text is not None
    new_hash = input_hash(text)
    session.commit()
    _, snapshot = load_snapshot(session)
    assert snapshot.semantic_ids == (product_ids[1],)
    session.rollback()

    assert backfill_embeddings(sessions, fake) == 1
    stored = session.get(ProductTextEmbedding, (product_ids[0], MODEL_VERSION))
    assert stored.input_hash == new_hash
    assert load_snapshot(session)[0] == generation + 1

    document = session.get(SearchDocument, product_ids[0])
    document.description = " "
    title = document.title
    session.commit()
    _, snapshot = load_snapshot(session)
    assert snapshot.semantic_ids == (product_ids[1],)
    assert snapshot.keyword.rank(title, {product_ids[0]}) == [product_ids[0]]
    assert backfill_embeddings(sessions, fake) == 0


def test_query_vectors_are_cached_and_counted():
    fake = FakeEncoder()
    snapshot = SearchSnapshot(BM25Index([(1, "hat"), (2, "shoe")]), (1, 2), np.stack([axis(0), axis(1)]))
    encoder = BoundedQueryEncoder(lambda: fake, timeout=1, cache_size=1)
    try:
        encoder.warm().result(timeout=1)
        first = snapshot.rank("hat", {1, 2}, encoder)
        assert snapshot.rank("hat", {1, 2}, encoder) == first
        assert fake.batches == [["hat"]]
        snapshot.rank("shoe", {1, 2}, encoder)
        snapshot.rank("hat", {1, 2}, encoder)
        assert fake.batches == [["hat"], ["shoe"], ["hat"]]
        assert encoder.stats() == {"queries": 4, "cache_hits": 1, "semantic_fallbacks": 0, "cache_entries": 1,
                                   "cache_size": 1}
    finally:
        encoder.close()
    disabled = BoundedQueryEncoder(lambda: fake, timeout=1, cache_size=0)
    try:
        disabled.warm().result(timeout=1)
        disabled.embed("hat")
        disabled.embed("hat")
        assert disabled.stats()["cache_hits"] == 0
    finally:
        disabled.close()
