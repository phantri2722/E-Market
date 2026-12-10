from collections import defaultdict
from dataclasses import dataclass, field
from functools import cached_property

import numpy as np

from backend.commerce.catalog.schemas import CategorySummary

from .accessories import configured_penalty, demote_accessories
from .bm25 import CANDIDATE_LIMIT, BM25Index, normalize_lexical_text, tokenize
from .embeddings import BoundedQueryEncoder, VectorBatch
from .schemas import CATEGORY_PREVIEW_LIMIT, PRODUCT_PREVIEW_LIMIT
from .spelling import SpellingCorrector, spelling_enabled

RRF_CONSTANT = 60
PREVIEW_CANDIDATE_LIMIT = 20
PREVIEW_SEMANTIC_TIMEOUT = 0.120


def starts_with(words: tuple[str, ...], prefix: tuple[str, ...], *, strict: bool = False) -> bool:
    length = len(prefix)
    return (
        len(words) >= length
        and words[:length - 1] == prefix[:-1]
        and words[length - 1].startswith(prefix[-1])
        and (not strict or words[length - 1] != prefix[-1])
    )


def category_previews(query: str, categories: list[CategorySummary]) -> list[CategorySummary]:
    prefix = tuple(tokenize(query))
    if not prefix:
        return []
    normalized_query = normalize_lexical_text(query)
    matches = []
    for category in categories:
        normalized_name = normalize_lexical_text(category.name)
        words = tuple(tokenize(category.name))
        if normalized_name == normalized_query:
            priority = 0
        elif starts_with(words, prefix):
            priority = 1
        elif any(starts_with(words[start:], prefix) for start in range(1, len(words))):
            priority = 2
        else:
            continue
        matches.append((priority, normalized_name, category.slug, category))
    matches.sort(key=lambda match: match[:3])
    return [category for _, _, _, category in matches[:CATEGORY_PREVIEW_LIMIT]]


def fused_scores(*rankings: list[int], weights: tuple[float, ...] | None = None) -> dict[int, float]:
    scores: dict[int, float] = defaultdict(float)
    if weights is None:
        weights = (1.0,) * len(rankings)
    for ranking, weight in zip(rankings, weights, strict=True):
        for position, product_id in enumerate(dict.fromkeys(ranking), 1):
            scores[product_id] += weight / (RRF_CONSTANT + position)
    return scores


def reciprocal_rank_fusion(*rankings: list[int], weights: tuple[float, ...] | None = None) -> list[int]:
    scores = fused_scores(*rankings, weights=weights)
    return sorted(scores, key=lambda product_id: (-scores[product_id], product_id))


@dataclass(frozen=True)
class SearchSnapshot:
    keyword: BM25Index
    semantic_ids: tuple[int, ...]
    vectors: VectorBatch
    title_words: dict[int, tuple[str, ...]] = field(default_factory=dict)
    titles: dict[int, str] = field(default_factory=dict)

    def semantic_rank(
        self, query_vector: VectorBatch, eligible_ids: set[int], limit: int = CANDIDATE_LIMIT,
    ) -> list[int]:
        positions = [
            position for position, product_id in enumerate(self.semantic_ids)
            if product_id in eligible_ids
        ]
        if not positions:
            return []
        scores = self.vectors[positions] @ query_vector
        ranked = sorted(zip(positions, scores, strict=True),
                        key=lambda item: (-item[1], self.semantic_ids[item[0]]))
        return [self.semantic_ids[position] for position, _ in ranked[:limit]]

    @cached_property
    def spelling(self) -> SpellingCorrector:
        return SpellingCorrector(self.title_words, lambda word: word in self.keyword.postings)

    def rank(
        self, query: str, eligible_ids: set[int], encoder: BoundedQueryEncoder | None = None,
        accessory_penalty: float | None = None, correct_spelling: bool | None = None,
    ) -> list[int]:
        if spelling_enabled() if correct_spelling is None else correct_spelling:
            query = self.spelling.correct(query)
        rankings = [self.keyword.rank(query, eligible_ids)]
        if encoder is not None and eligible_ids.intersection(self.semantic_ids) and tokenize(query):
            query_vector = encoder.embed(query)
            if query_vector is not None:
                rankings.append(self.semantic_rank(query_vector, eligible_ids))
        penalty = configured_penalty() if accessory_penalty is None else accessory_penalty
        return demote_accessories(fused_scores(*rankings), self.titles, query, penalty)

    def preview_rank(
        self, query: str, eligible_ids: set[int], encoder: BoundedQueryEncoder | None = None,
    ) -> list[int]:
        prefix = tuple(tokenize(query))
        if len(query) < 2 or not prefix:
            return []
        # Until popularity scores are produced, title-prefix ties use product ID.
        matching_titles = sorted(
            product_id for product_id, words in self.title_words.items()
            if product_id in eligible_ids
            and any(starts_with(words[start:], prefix) for start in range(len(words)))
        )
        if len(query) == 2:
            return matching_titles[:PREVIEW_CANDIDATE_LIMIT]

        title_rank = matching_titles[:PREVIEW_CANDIDATE_LIMIT]
        lexical = self.keyword.rank(query, eligible_ids)[:PREVIEW_CANDIDATE_LIMIT]
        semantic = []
        if encoder is not None and eligible_ids.intersection(self.semantic_ids):
            vector = encoder.embed(query, timeout=PREVIEW_SEMANTIC_TIMEOUT)
            if vector is not None:
                semantic = self.semantic_rank(vector, eligible_ids, PREVIEW_CANDIDATE_LIMIT)

        ranked = reciprocal_rank_fusion(title_rank, lexical, semantic)
        for product_id in title_rank:
            words = self.title_words[product_id]
            if any(starts_with(words[start:], prefix, strict=True) for start in range(len(words))):
                if product_id not in ranked[:PRODUCT_PREVIEW_LIMIT]:
                    ranked.remove(product_id)
                    ranked.insert(PRODUCT_PREVIEW_LIMIT - 1, product_id)
                break
        return ranked
