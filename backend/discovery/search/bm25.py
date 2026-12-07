import math
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable

K1 = 1.2
B = 0.75
CANDIDATE_LIMIT = 200


def normalize_lexical_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text.casefold().replace("đ", "d"))
    return "".join(char for char in normalized if not unicodedata.combining(char))


def tokenize(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", normalize_lexical_text(text))


class BM25Index:
    def __init__(self, documents: Iterable[tuple[int, str]]) -> None:
        self.postings: dict[str, list[tuple[int, int]]] = defaultdict(list)
        self.lengths: dict[int, int] = {}
        for product_id, text in documents:
            counts = Counter(tokenize(text))
            self.lengths[product_id] = counts.total()
            for term, frequency in counts.items():
                self.postings[term].append((product_id, frequency))

        self.average_length = sum(self.lengths.values()) / max(len(self.lengths), 1) or 1

    def rank(self, query: str, eligible_ids: set[int]) -> list[int]:
        scores: dict[int, float] = defaultdict(float)
        for term in dict.fromkeys(tokenize(query)):
            posting = self.postings.get(term, [])
            document_frequency = len(posting)
            inverse_frequency = math.log1p(
                (len(self.lengths) - document_frequency + 0.5) / (document_frequency + 0.5)
            )
            for product_id, frequency in posting:
                if product_id not in eligible_ids:
                    continue
                length_factor = 1 - B + B * self.lengths[product_id] / self.average_length
                scores[product_id] += (
                    inverse_frequency * frequency * (K1 + 1) / (frequency + K1 * length_factor)
                )
        return sorted(scores, key=lambda product_id: (-scores[product_id], product_id))[:CANDIDATE_LIMIT]
