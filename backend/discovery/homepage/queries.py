from datetime import UTC, datetime

from sqlalchemy import Integer, and_, func, literal, or_, select
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Category, Inventory, Product
from backend.commerce.catalog.queries import product_summary, product_summary_query
from backend.discovery.search.embeddings import MODEL_VERSION
from backend.discovery.search.models import ProductTextEmbedding

from .models import ProductPopularityRank, ProductPopularityRanking
from .profile_queries import load_current_interest
from .profiles import current_product_vector
from .schemas import PopularCursor, PopularPage, RecommendedPage


class RankingExpired(Exception):
    pass


def list_popular_products(session: Session, limit: int, cursor: PopularCursor | None) -> PopularPage:
    generation = None
    ranking = ProductPopularityRanking
    if cursor is None:
        generation = session.scalar(select(ranking).order_by(ranking.scheduled_for.desc()).limit(1)
                                    .with_for_update(read=True))
    elif cursor.generation is not None:
        generation = session.get(ranking, cursor.generation, with_for_update={"read": True})
        if generation is None:
            raise RankingExpired

    query = product_summary_query().where(Inventory.quantity > 0)
    position = literal(None, Integer)
    if generation is not None:
        rank = ProductPopularityRank
        position = rank.position
        query = query.outerjoin(rank, and_(rank.product_id == Product.id, rank.ranking_id == generation.id))
        if cursor is not None and cursor.position is not None:
            query = query.where(or_(rank.position > cursor.position, rank.position.is_(None)))
        elif cursor is not None:
            query = query.where(rank.position.is_(None), Product.id > cursor.product_id)
        query = query.order_by(position.asc().nulls_last())
    elif cursor is not None:
        query = query.where(Product.id > cursor.product_id)

    rows = session.execute(query.add_columns(position).order_by(Product.id).limit(limit + 1)).all()
    items = [product_summary(*row[:-1]) for row in rows[:limit]]
    next_cursor = None
    if len(rows) > limit:
        next_cursor = PopularCursor(generation=generation.id if generation else None, position=rows[limit - 1][-1],
                                    product_id=int(items[-1].id)).encode()
    total_count = session.scalar(
        select(func.count(Product.id)).join(Inventory).where(
            Product.status == "active", Inventory.quantity > 0,
        )
    ) or 0
    return PopularPage(items=items, next_cursor=next_cursor, total_count=total_count,
                       ranking_at=generation.scheduled_for.astimezone(UTC) if generation else None)


def list_recommended_products(session: Session, buyer_id: int, limit: int, offset: int,
                              max_price_vnd: int | None) -> RecommendedPage:
    interest = load_current_interest(session, buyer_id, datetime.now(UTC))

    query = product_summary_query().where(Inventory.quantity > 0)
    count_query = select(func.count(Product.id)).join(Inventory).where(
        Product.status == "active", Inventory.quantity > 0,
    )
    if max_price_vnd is not None:
        query = query.where(Product.unit_price <= max_price_vnd)
        count_query = count_query.where(Product.unit_price <= max_price_vnd)
    if interest is None:
        rows = session.execute(query.order_by(Product.id).offset(offset).limit(limit + 1)).all()
        return RecommendedPage(items=[product_summary(*row) for row in rows[:limit]],
                               next_offset=offset + limit if len(rows) > limit else None,
                               total_count=session.scalar(count_query) or 0, mode="catalog")

    embedding = ProductTextEmbedding
    rows = session.execute(query.add_columns(Category.name, embedding.input_hash, embedding.embedding).outerjoin(embedding, and_(
        embedding.product_id == Product.id, embedding.model_version == MODEL_VERSION,
    ))).all()

    def rank(row):
        candidate = current_product_vector(row[0], *row[-3:])
        return (candidate is None, 0.0 if candidate is None else -float(candidate @ interest), row[0].id)

    ranked = sorted(rows, key=rank)
    end = offset + limit
    return RecommendedPage(items=[product_summary(*row[:-3]) for row in ranked[offset:end]],
                           next_offset=end if len(rows) > end else None,
                           total_count=len(ranked), mode="personalized")
