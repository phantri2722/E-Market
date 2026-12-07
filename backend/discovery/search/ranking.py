from collections import defaultdict
from dataclasses import dataclass

import numpy as np

from .bm25 import CANDIDATE_LIMIT, BM25Index, tokenize
from .embeddings import BoundedQueryEncoder, VectorBatch

RRF_CONSTANT = 60


def reciprocal_rank_fusion(*rankings: list[int]) -> list[int]:
    scores: dict[int, float] = defaultdict(float)
    for ranking in rankings:
        for position, product_id in enumerate(dict.fromkeys(ranking), 1):
            scores[product_id] += 1 / (RRF_CONSTANT + position)
    return sorted(scores, key=lambda product_id: (-scores[product_id], product_id))


@dataclass(frozen=True)
class SearchSnapshot:
    keyword: BM25Index
    semantic_ids: tuple[int, ...]
    vectors: VectorBatch

    def semantic_rank(self, query_vector: VectorBatch, eligible_ids: set[int]) -> list[int]:
        positions = [
            position for position, product_id in enumerate(self.semantic_ids)
            if product_id in eligible_ids
        ]
        if not positions:
            return []
        scores = self.vectors[positions] @ query_vector
        ranked = sorted(zip(positions, scores, strict=True),
                        key=lambda item: (-item[1], self.semantic_ids[item[0]]))
        return [self.semantic_ids[position] for position, _ in ranked[:CANDIDATE_LIMIT]]

    def rank(self, query: str, eligible_ids: set[int], encoder: BoundedQueryEncoder | None = None) -> list[int]:
        lexical = self.keyword.rank(query, eligible_ids)
        if encoder is None or not eligible_ids.intersection(self.semantic_ids) or not tokenize(query):
            return lexical
        query_vector = encoder.embed(query)
        if query_vector is None:
            return lexical
        semantic = self.semantic_rank(query_vector, eligible_ids)
        return reciprocal_rank_fusion(lexical, semantic)
