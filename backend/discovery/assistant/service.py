"""Shopping assistant: constraints from chat -> recommendation engine -> catalog-grounded suggestions."""

import re

from fastapi import HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Category, Inventory, Product, Shop
from backend.commerce.catalog.queries import product_summary, product_summary_query
from backend.discovery.search.routes import request_ranking
from backend.discovery.search.schemas import RankRequest

from .interpreter import ChatTurn, fold, interpret
from .schemas import AssistantReply, AssistantRequest, Suggestion

SUGGESTION_LIMIT = 5


def _eligible_ids(session: Session, cap: int | None) -> list[int]:
    """Same eligibility as recommendations (SPEC-09): active, in stock, and within the per-item cap."""
    query = (select(Product.id).join(Inventory, Inventory.product_id == Product.id)
             .where(Product.status == "active", Inventory.quantity > 0))
    if cap is not None:
        query = query.where(Product.unit_price <= cap)
    return list(session.scalars(query))


def _keyword_ranking(session: Session, words: list[str], eligible: set[int]) -> list[int]:
    """Fallback when the hybrid search service is unavailable: rank by how many request words appear."""
    if not words or not eligible:
        return []
    text = func.lower(func.concat_ws(" ", Product.name, Product.brand, Category.name, Product.description))
    score = sum(case((text.contains(word), 1), else_=0) for word in words)
    rows = session.scalars(
        select(Product.id).join(Category, Category.id == Product.category_id)
        .where(Product.id.in_(eligible), score > 0)
        .order_by(score.desc(), Product.id).limit(SUGGESTION_LIMIT * 4)
    )
    return list(rows)


def _evidence(words: list[str], product: Product, category_name: str) -> tuple[list[str], list[str]]:
    """Split the request words into those the listing text confirms and those it does not."""
    haystack = fold(" ".join(filter(None, [product.name, product.brand or "", category_name, product.description])))
    confirmed = [word for word in words if re.search(rf"\b{re.escape(word)}", haystack)]
    return confirmed, [word for word in words if word not in confirmed]


def reply(session: Session, body: AssistantRequest) -> AssistantReply:
    turns = [ChatTurn(role=turn.role, content=turn.content) for turn in body.messages]
    request, interpreter = interpret(turns)
    cap = request.max_price_vnd
    if body.max_price_vnd is not None:
        cap = min(cap, int(body.max_price_vnd)) if cap else int(body.max_price_vnd)
    constraints = {"query": request.query, "max_price_vnd": str(cap) if cap else None}
    if request.clarification:
        return AssistantReply(message=request.clarification, needs_clarification=True, suggestions=[],
                              interpreter=interpreter, **constraints)

    eligible = _eligible_ids(session, cap)
    session.rollback()
    words = [word for word in re.findall(r"[a-z0-9]+", fold(request.query)) if len(word) > 2]
    try:
        ranked = request_ranking(RankRequest(q=request.query, eligible_ids=eligible)).product_ids if eligible else []
    except HTTPException:
        ranked = _keyword_ranking(session, words, set(eligible))

    rows = session.execute(product_summary_query().add_columns(Category.name, Inventory.quantity.label("stock"))
                           .where(Product.id.in_(ranked[:SUGGESTION_LIMIT * 4]))).all()
    by_id = {row[0].id: row for row in rows}
    suggestions: list[Suggestion] = []
    missing_everywhere = set(words)
    for product_id in ranked:
        row = by_id.get(product_id)
        if row is None:
            continue
        product, category_slug, shop, quantity, image_url, category_name, stock = row
        # Recheck live eligibility: the ranking may be older than the catalog (REQ-27).
        if product.status != "active" or not stock or (cap is not None and product.unit_price > cap):
            continue
        confirmed, unconfirmed = _evidence(words, product, category_name)
        missing_everywhere &= set(unconfirmed)
        if words and not confirmed:
            continue
        reasons = []
        if confirmed:
            reasons.append("Listing mentions " + ", ".join(f"“{word}”" for word in confirmed) + ".")
        reasons.append(f"Category: {category_name}." + (f" Brand: {product.brand}." if product.brand else ""))
        price = f"{product.unit_price:,} VND"
        reasons.append(f"Price {price}" + (f", within your {cap:,} VND limit." if cap else "."))
        reasons.append(f"{stock} in stock from {shop.name} ({shop.province_code}).")
        if unconfirmed:
            reasons.append("Not stated in the listing: " + ", ".join(f"“{word}”" for word in unconfirmed) + ".")
        suggestions.append(Suggestion(product=product_summary(product, category_slug, shop, quantity, image_url),
                                      reasons=reasons))
        if len(suggestions) == SUGGESTION_LIMIT:
            break

    if not suggestions:
        budget = f" at or under {cap:,} VND" if cap else ""
        message = (f"I could not find an in-stock listing for “{request.query}”{budget} that the catalog confirms. "
                   "Try a broader description or a higher budget.")
    else:
        message = f"Here are {len(suggestions)} in-stock listings for “{request.query}”"
        message += f" at or under {cap:,} VND." if cap else "."
        if missing_everywhere and words:
            message += (" None of these listings confirms " + ", ".join(f"“{w}”" for w in sorted(missing_everywhere))
                        + ", so check the details before buying.")
    return AssistantReply(message=message, needs_clarification=False, suggestions=suggestions,
                          interpreter=interpreter, **constraints)

