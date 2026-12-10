import numpy as np
import pytest

from backend.discovery.search.bm25 import BM25Index, tokenize
from backend.discovery.search.embeddings import DIMENSIONS
from backend.discovery.search.ranking import SearchSnapshot
from backend.discovery.search.spelling import SpellingCorrector, edit_distance, spelling_enabled

TITLES = [
    "Acer Aspire Laptop 15.6 inch",
    "Lenovo IdeaPad Laptop with Webcam",
    "HP Chromebook Laptop 14",
    "Logitech Wireless Keyboard",
    "Mechanical Gaming Keyboard RGB",
    "Wireless Mouse Silent",
    "Running Sneakers for Men",
    "Canvas Sneakers for Women",
    "School Backpack Waterproof",
    "Travel Backpack for Hiking",
    "Leather Purse for Women",
    "Crossbody Purse with Strap",
    "Laptop Lamp",  # "lamp" and "laptop" both exist, so neither is changed
]
DESCRIPTION_ONLY = "aptopia"  # a word that only appears in a description


def snapshot():
    documents = [(i, title) for i, title in enumerate(TITLES, 1)]
    keyword = BM25Index(documents + [(99, f"Gift Card {DESCRIPTION_ONLY}")])
    return SearchSnapshot(
        keyword, (), np.zeros((0, DIMENSIONS), dtype=np.float32),
        title_words={i: tuple(tokenize(title)) for i, title in documents},
        titles=dict(documents),
    ), {i for i, _ in documents} | {99}


@pytest.mark.parametrize(("typo", "expected"), [
    ("aptop", "laptop"),
    ("labtop", "laptop"),
    ("laptp", "laptop"),
    ("keybord", "keyboard"),
    ("sneekers", "sneakers"),
    ("bakcpack", "backpack"),
    ("pruse", "purse"),
    ("crossbody pruse", "crossbody purse"),
    ("wireles keybord", "wireless keyboard"),
])
def test_misspelled_words_are_corrected_to_title_words(typo, expected):
    search, _ = snapshot()
    assert search.spelling.correct(typo) == expected


@pytest.mark.parametrize("query", ["laptop", "lamp", "Laptop Lamp", "hp 14", "pc", "xyzzyq", DESCRIPTION_ONLY])
def test_known_short_and_unmatched_words_are_left_alone(query):
    search, _ = snapshot()
    assert search.spelling.correct(query) == query


def test_candidates_must_appear_in_more_than_one_title():
    corrector = SpellingCorrector({1: ("webcam",), 2: ("laptop",), 3: ("laptop",)}, lambda word: False)
    assert corrector.correct_word("webcma") == "webcma"
    assert corrector.correct_word("laptpo") == "laptop"


def test_edit_distance_counts_swapped_neighbours_as_one_edit():
    assert edit_distance("bakcpack", "backpack", 2) == 1
    assert edit_distance("aptop", "laptop", 1) == 1
    assert edit_distance("abcdef", "uvwxyz", 2) == 3


def test_typo_query_ranks_like_the_correct_query():
    search, eligible = snapshot()
    assert search.rank("aptop", eligible, correct_spelling=False) == []
    assert search.rank("aptop", eligible) == search.rank("laptop", eligible)
    assert set(search.rank("aptop", eligible)[:4]) == {1, 2, 3, 13}


def test_correction_can_be_disabled(monkeypatch):
    search, eligible = snapshot()
    monkeypatch.setenv("EMARKET_SEARCH_SPELLING", "0")
    assert not spelling_enabled()
    assert search.rank("aptop", eligible) == []
    monkeypatch.setenv("EMARKET_SEARCH_SPELLING", "1")
    assert spelling_enabled()
