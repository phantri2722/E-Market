from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

import numpy as np

from backend.commerce.catalog.models import Product
from backend.discovery.search.embeddings import DIMENSIONS, embedding_text, input_hash

WINDOW = 60
HALF_LIFE = 14


@dataclass(frozen=True)
class Evidence:
    views: set[tuple[int, date]]
    cart_adds: set[tuple[int, date]]
    orders: dict[tuple[int, date], set[int]]
    searches: set[tuple[int, date]]


@dataclass(frozen=True)
class InterestVector:
    embedding: list[float] | None
    valid_until: datetime


def unit_vector(value: list[float] | None, *, dimensions: int = DIMENSIONS) -> np.ndarray | None:
    if value is None:
        return None
    vector = np.asarray(value, dtype=np.float64)
    if vector.shape != (dimensions,) or not np.isfinite(vector).all():
        return None
    norm = np.linalg.norm(vector)
    return vector / norm if np.isfinite(norm) and norm > 0 else None


def current_product_vector(product: Product, category_name: str, expected_hash: str | None,
                           embedding: list[float] | None) -> np.ndarray | None:
    if expected_hash is None:
        return None
    text = embedding_text(product.name, category_name, product.brand, product.description)
    return unit_vector(embedding) if text is not None and input_hash(text) == expected_hash else None


def qualifies(evidence: Evidence, products: dict[int, np.ndarray], today: date) -> bool:
    def recent(day: date) -> bool:
        return 0 <= (today - day).days < WINDOW

    return (len({product for product, day in evidence.views if recent(day) and product in products}) >= 2
            or any(recent(day) and product in products for product, day in evidence.cart_adds)
            or any(recent(day) and not ids.isdisjoint(products) for (_, day), ids in evidence.orders.items()))


def build_interest_vector(
    evidence: Evidence, products: dict[int, np.ndarray], phrases: dict[int, np.ndarray], today: date,
) -> InterestVector | None:
    def recent(day: date) -> bool:
        return 0 <= (today - day).days < WINDOW

    if not qualifies(evidence, products, today):
        return None
    views = [(product, day) for product, day in sorted(evidence.views) if recent(day) and product in products]
    carts = [(product, day) for product, day in sorted(evidence.cart_adds) if recent(day) and product in products]
    orders = [(day, sorted(ids & products.keys())) for (_, day), ids in sorted(evidence.orders.items()) if recent(day)]
    signals = [(products[product], day, 1.0) for product, day in views]
    signals.extend((products[product], day, 3.0) for product, day in carts)
    signals.extend((products[product], day, 5.0 / len(ids)) for day, ids in orders for product in ids)
    signals.extend((phrases[phrase], day, 2.0) for phrase, day in sorted(evidence.searches)
                   if recent(day) and phrase in phrases)
    total = np.zeros(DIMENSIONS, dtype=np.float64)
    total_weight = 0.0
    for vector, day, base in signals:
        weight = base * 0.5 ** ((today - day).days / HALF_LIFE)
        total += vector * weight
        total_weight += weight
    vector = unit_vector((total / total_weight).tolist())
    first_expiry = min(day for _, day, _ in signals) + timedelta(days=WINDOW)
    return InterestVector(vector.tolist() if vector is not None else None, datetime.combine(first_expiry, time.min, UTC))
