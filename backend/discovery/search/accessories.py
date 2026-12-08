"""Demote accessories of the searched product, such as "Laptop Stand" for the query "laptop".

BM25 rewards titles that repeat the query term, and accessory titles name the product they fit
("Laptop Stand, Laptop Stand Cooling Pad for Laptop"). Without this step a buyer searching for a
device mostly sees its accessories. A title counts as an accessory of the query when an accessory noun
directly follows a query word, when an accessory noun is followed by "for" before any query word, or
when the title says "compatible with" or "replacement". Queries that name an accessory ("phone case")
are left unchanged. Demotion applies only to short product-type queries (at most two content words);
descriptive queries such as "something to keep my phone upright" can ask for an accessory without naming
it. It is also skipped when too few non-accessory results remain to replace the demoted ones.

Set EMARKET_SEARCH_ACCESSORY_PENALTY=1 to disable. The default multiplies the fused score by 0.5.
"""

import os
import re

from .bm25 import normalize_lexical_text, tokenize

DEFAULT_PENALTY = 0.5
GUARD_WINDOW = 30
GUARD_MIN_MAIN = 8
MAX_QUERY_WORDS = 2

# Nouns that, directly after the searched product's name, describe an accessory of it ("Laptop Stand").
ACCESSORY_NOUNS = frozenset({
    "adapter", "band", "battery", "cable", "case", "charger", "clip", "cord", "cover", "cushion", "decal",
    "dock", "earpad", "eartip", "frame", "hanger", "holder", "hook", "mount", "organizer", "pad", "part",
    "protector", "rack", "refill", "replacement", "riser", "screen", "sharpener", "shelf", "skin", "sleeve",
    "stand", "sticker", "tip",
})
# Nouns that make "<noun> for ..." an accessory ("Case for iPhone"); "Backpack for Girls" is not.
FOR_NOUNS = frozenset({
    "adapter", "band", "battery", "cable", "case", "charger", "cord", "cover", "decal", "dock", "earpad",
    "eartip", "holder", "mount", "protector", "refill", "skin", "sleeve", "stand", "tip",
})
STOPWORDS = frozenset({
    "a", "an", "and", "are", "at", "be", "by", "can", "for", "from", "how", "i", "in", "is", "it", "me", "my",
    "of", "on", "or", "some", "something", "that", "the", "to", "what", "which", "while", "who", "with",
})
GENERIC_ACCESSORY = re.compile(r"\bcompatible (?:with|for)\b|\breplacement\b")
# Clothing phrases that contain an accessory noun but describe the garment itself.
GARMENT_PHRASES = re.compile(
    r"\b(?:short|long|cap|3 4|half|puff|flutter|bell)[ -]?sleeves?\b|\bsleeveless\b"
    r"|\bcover[ -]?ups?\b|\bstand[ -]?collar\b|\bair cushion\b|\bhard[ -]?cover\b"
)
JOINERS = re.compile(r"\b(?:with|and|w)\b|[&,/|+(\[]")


def configured_penalty() -> float:
    try:
        value = float(os.environ.get("EMARKET_SEARCH_ACCESSORY_PENALTY", DEFAULT_PENALTY))
    except ValueError:
        return DEFAULT_PENALTY
    return min(max(value, 0.0), 1.0)


def singular(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def words(text: str) -> list[str]:
    return [singular(word) for word in tokenize(text)]


def content_words(query: str) -> frozenset[str]:
    return frozenset(word for word in words(query) if word not in STOPWORDS and not word.isdigit())


def is_accessory(title: str, query_words: frozenset[str]) -> bool:
    if not query_words or query_words & ACCESSORY_NOUNS:
        return False
    text = GARMENT_PHRASES.sub(" ", normalize_lexical_text(title))
    if GENERIC_ACCESSORY.search(text):
        return True
    for segment in JOINERS.split(text):
        tokens = words(segment)
        if any(token in query_words and ACCESSORY_NOUNS.intersection(tokens[i + 1:i + 3])
               for i, token in enumerate(tokens)):
            return True
    tokens = words(text)
    return any(
        tokens[i] in FOR_NOUNS and tokens[i + 1] == "for" and query_words.isdisjoint(tokens[:i])
        for i in range(len(tokens) - 1)
    )


def demote_accessories(scores: dict[int, float], titles: dict[int, str], query: str, penalty: float) -> list[int]:
    """Order products by score after multiplying accessory scores by the penalty."""
    ordered = sorted(scores, key=lambda product_id: (-scores[product_id], product_id))
    query_words = content_words(query)
    if (penalty >= 1 or not titles or not query_words or len(query_words) > MAX_QUERY_WORDS
            or query_words & ACCESSORY_NOUNS):
        return ordered
    accessories = {pid for pid in ordered if pid in titles and is_accessory(titles[pid], query_words)}
    head = ordered[:GUARD_WINDOW]
    if not accessories or sum(pid not in accessories for pid in head) < GUARD_MIN_MAIN:
        return ordered
    adjusted = {pid: score * penalty if pid in accessories else score for pid, score in scores.items()}
    return sorted(adjusted, key=lambda product_id: (-adjusted[product_id], product_id))
