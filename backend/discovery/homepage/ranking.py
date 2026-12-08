import logging
from datetime import UTC, datetime, timedelta
from threading import Event
from time import monotonic

from sqlalchemy import BigInteger, Date, Numeric, cast, delete, func, insert, literal, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from .models import DailyProductPopularity, ProductPopularityRank, ProductPopularityRanking

logger = logging.getLogger(__name__)
INTERVAL = timedelta(minutes=5)
RETENTION = timedelta(hours=1)


def ranking_slot(now: datetime) -> datetime:
    now = now.astimezone(UTC)
    return now.replace(minute=now.minute - now.minute % 5, second=0, microsecond=0)


def publish_ranking(session: Session, now: datetime) -> tuple[int, int] | None:
    slot = ranking_slot(now)
    ranking_id = session.scalar(postgres_insert(ProductPopularityRanking).values(scheduled_for=slot)
                                .on_conflict_do_nothing().returning(ProductPopularityRanking.id))
    if ranking_id is None:
        return None

    daily = DailyProductPopularity
    today = slot.date()
    days_ago = cast(literal(today, Date) - daily.utc_day, Numeric)
    weight = func.power(literal("0.5").cast(Numeric), days_ago / 7)
    points = cast(daily.unique_viewers, BigInteger) + 3 * cast(daily.unique_cart_adders, BigInteger) + 10 * cast(
        daily.valid_paid_orders, BigInteger,
    )
    scores = (
        select(daily.product_id, func.round(func.sum(points * weight), 12).label("score"))
        .where(daily.utc_day.between(today - timedelta(days=29), today)).group_by(daily.product_id)
        .subquery()
    )
    published = insert(ProductPopularityRank).from_select(
        ["ranking_id", "product_id", "position", "score"],
        select(literal(ranking_id, BigInteger), scores.c.product_id,
               func.row_number().over(order_by=(scores.c.score.desc(), scores.c.product_id)), scores.c.score)
        .where(scores.c.score > 0),
    ).returning(ProductPopularityRank.product_id).cte("published_ranks")
    count = session.execute(select(func.count()).select_from(published)).scalar_one()
    return ranking_id, count


def prune_rankings(session: Session, now: datetime) -> None:
    ranking = ProductPopularityRanking
    latest_id = select(ranking.id).order_by(ranking.scheduled_for.desc()).limit(1).scalar_subquery()
    session.execute(delete(ranking).where(ranking.scheduled_for < now - RETENTION, ranking.id != latest_id))


def maintain_rankings(sessions: sessionmaker[Session], stop: Event) -> None:
    while not stop.is_set():
        now = datetime.now(UTC)
        started = monotonic()
        try:
            with sessions.begin() as session:
                published = publish_ranking(session, now)
            if published is not None:
                generation, count = published
                logger.info("popularity_published generation=%d scheduled_for=%s products=%d elapsed_ms=%.1f",
                            generation, ranking_slot(now).isoformat(), count, (monotonic() - started) * 1000)
            with sessions.begin() as session:
                prune_rankings(session, now)
        except SQLAlchemyError as exc:
            logger.warning("popularity_refresh_failed error=%s", type(exc).__name__)
            stop.wait(5)
            continue
        remaining = (ranking_slot(now) + INTERVAL - datetime.now(UTC)).total_seconds()
        stop.wait(max(0, remaining))
