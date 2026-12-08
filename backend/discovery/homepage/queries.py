from datetime import UTC

from sqlalchemy import Integer, and_, literal, or_, select
from sqlalchemy.orm import Session

from backend.commerce.catalog.models import Inventory, Product
from backend.commerce.catalog.queries import product_summary, product_summary_query

from .models import ProductPopularityRank, ProductPopularityRanking
from .schemas import PopularCursor, PopularPage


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
    return PopularPage(items=items, next_cursor=next_cursor,
                       ranking_at=generation.scheduled_for.astimezone(UTC) if generation else None)
