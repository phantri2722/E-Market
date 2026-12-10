"""Correct misspelled query words against the words used in product titles ("aptop" -> "laptop").

BM25 only matches exact words, and MiniLM splits an unknown word into pieces with an unrelated meaning,
so a single misspelled word returns unrelated products. A query word is corrected only when it appears
nowhere in the catalog (no title and no indexed text) and a title word is within one edit for words of
up to five letters, or two edits for longer words. Replacing the first letter counts as two edits because
people rarely mistype it. Among equally close candidates the word used in the most titles wins. Words that
exist anywhere in the catalog, short words, and numbers are never changed.

Set EMARKET_SEARCH_SPELLING=0 to disable.
"""

import os
from collections import Counter, defaultdict
from collections.abc import Callable

from .bm25 import tokenize

MIN_WORD_LENGTH = 4
MIN_CANDIDATE_TITLES = 2
FIRST_LETTER_COST = 2  # people rarely mistype the first letter: "sandles" is "sandals", not "handles"


def spelling_enabled() -> bool:
    return os.environ.get("EMARKET_SEARCH_SPELLING", "1").strip() != "0"


def max_edits(word: str) -> int:
    return 1 if len(word) <= 5 else 2


def edit_distance(source: str, target: str, limit: int) -> int:
    """Optimal string alignment distance (insert, delete, substitute, swap neighbours), capped at limit + 1.

    Replacing the first letter counts as two edits; adding or dropping it counts as one ("aptop").
    """
    if abs(len(source) - len(target)) > limit:
        return limit + 1
    previous2: list[int] = []
    previous = list(range(len(target) + 1))
    for i, source_char in enumerate(source, 1):
        current = [i] + [0] * len(target)
        for j, target_char in enumerate(target, 1):
            cost = (source_char != target_char) * (FIRST_LETTER_COST if i == j == 1 else 1)
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and source_char == target[j - 2] and source[i - 2] == target_char:
                current[j] = min(current[j], previous2[j - 2] + 1)
        if min(current) > limit:
            return limit + 1
        previous2, previous = previous, current
    return previous[-1]


class SpellingCorrector:
    def __init__(self, title_words: dict[int, tuple[str, ...]], known: Callable[[str], bool]) -> None:
        self.title_frequency = Counter(word for words in title_words.values() for word in set(words))
        self.known = known
        self.candidates: dict[int, list[str]] = defaultdict(list)
        for word, count in self.title_frequency.items():
            if count >= MIN_CANDIDATE_TITLES and word.isalpha():
                self.candidates[len(word)].append(word)

    def correct_word(self, word: str) -> str:
        if len(word) < MIN_WORD_LENGTH or not word.isalpha() or word in self.title_frequency or self.known(word):
            return word
        limit = max_edits(word)
        best: tuple[int, int, str] | None = None
        for length in range(len(word) - limit, len(word) + limit + 1):
            for candidate in self.candidates.get(length, ()):
                distance = edit_distance(word, candidate, limit)
                if distance <= limit:
                    key = (distance, -self.title_frequency[candidate], candidate)
                    if best is None or key < best:
                        best = key
        return best[2] if best else word

    def correct(self, query: str) -> str:
        words = tokenize(query)
        corrected = [self.correct_word(word) for word in words]
        return " ".join(corrected) if corrected != words else query
