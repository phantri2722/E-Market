import numpy as np
import pytest

from backend.discovery.search.accessories import configured_penalty, content_words, head_noun, is_accessory
from backend.discovery.search.bm25 import BM25Index
from backend.discovery.search.embeddings import DIMENSIONS
from backend.discovery.search.ranking import SearchSnapshot


def query(text):
    return content_words(text)


@pytest.mark.parametrize(("text", "title", "expected"), [
    ("laptop", "Laptop Stand, Laptop Stand Cooling Pad for Desk", True),
    ("laptop", "Meffort Inc 15.6 Inch Laptop Notebook Skin Sticker Cover", True),
    ("laptop", "Alapmk Protective Cover Case for 11.6\" ASUS Chromebook", True),
    ("laptop", "Acer Aspire 3 Laptop, 17.3'' HD+ 1600 x 900, Intel Core i5", False),
    ("pencil", "Pencil Sharpeners Battery Operated Automatic", True),
    ("pencil", "Thinp Solid Carpenter Pencil with 12 Refill", False),
    ("monitor", "Single Monitor Desk Mount, Cast Aluminum", True),
    ("earbuds", "Replacement Silicone Eartips Earbuds Eargels", True),
    ("watch", "Sport Band Compatible with Apple Watch Bands 38mm", True),
    ("shirt", "VATPAVE Mens Casual Hawaiian Shirts Short Sleeve Button Down", False),
    ("jacket", "Faux Leather Jacket Long Sleeve Stand Collar", False),
    ("socks", "Athletic Socks with Cushion for Active Kids", False),
    ("handbag", "Large Purses for Women Shoulder Handbags Hobo Bag", False),
    ("phone case", "Bcov Galaxy Note 8 Case, Card Slot Wallet", False),
    ("bakcpack for school", "Backpack for Girls, Waterproof Kids Backpacks Princess School Bag", False),
    ("crossbody pruse", "Kipling Callie Crossbody Bag", False),
    ("notebook", "ANECDOTE. Lined Journal Notebook. Hard Cover, Ruled, Thick Paper", False),
    ("laptop", "LOVEVOOK Laptop Backpack for Women Work Travel", True),
    ("crossbody purse", "Rkrouco Women Crossbody Bag Multi-Pocket Nylon", False),
    ("planner", "Law of Attraction Life & Goal Planner - A 90 Day Journey Creating Your Dream Life - Organizer"
                " + Planner Stickers", False),
])
def test_accessories_of_the_searched_product_are_recognised(text, title, expected):
    assert is_accessory(title, query(text), head_noun(text)) is expected


def catalog(laptops, accessories):
    # Accessory titles repeat the query term, so BM25 ranks them first.
    documents = [(i, "laptop stand laptop stand for laptop") for i in range(1, accessories + 1)]
    documents += [(i, f"acer notebook laptop model {i}") for i in range(100, 100 + laptops)]
    snapshot = SearchSnapshot(
        BM25Index(documents), (), np.zeros((0, DIMENSIONS), dtype=np.float32),
        titles={product_id: text.title() for product_id, text in documents},
    )
    return snapshot, {product_id for product_id, _ in documents}


def test_device_query_ranks_devices_above_their_accessories():
    snapshot, eligible = catalog(laptops=10, accessories=4)
    assert snapshot.rank("laptop", eligible, accessory_penalty=1)[:4] == [1, 2, 3, 4]
    assert snapshot.rank("laptop", eligible, accessory_penalty=0.5)[:10] == list(range(100, 110))
    assert set(snapshot.rank("laptop", eligible, accessory_penalty=0.5)) == eligible


def test_accessories_stay_when_too_few_main_products_remain():
    snapshot, eligible = catalog(laptops=3, accessories=10)
    assert snapshot.rank("laptop", eligible, accessory_penalty=0.5) == snapshot.rank(
        "laptop", eligible, accessory_penalty=1,
    )


def test_accessory_and_descriptive_queries_and_snapshots_without_titles_keep_fused_order():
    snapshot, eligible = catalog(laptops=10, accessories=4)
    assert snapshot.rank("laptop stand", eligible, accessory_penalty=0.5)[:4] == [1, 2, 3, 4]
    assert snapshot.rank("laptop for my office desk at home", eligible, accessory_penalty=0.5) == snapshot.rank(
        "laptop for my office desk at home", eligible, accessory_penalty=1,
    )
    bare = SearchSnapshot(snapshot.keyword, (), snapshot.vectors)
    assert bare.rank("laptop", eligible, accessory_penalty=0.5)[:4] == [1, 2, 3, 4]


@pytest.mark.parametrize(("value", "expected"), [(None, 0.5), ("1", 1.0), ("0.3", 0.3), ("-2", 0.0), ("off", 0.5)])
def test_penalty_comes_from_the_environment(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("EMARKET_SEARCH_ACCESSORY_PENALTY", raising=False)
    else:
        monkeypatch.setenv("EMARKET_SEARCH_ACCESSORY_PENALTY", value)
    assert configured_penalty() == expected
