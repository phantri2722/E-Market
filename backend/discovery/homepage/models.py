from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, ForeignKey, Identity, Numeric, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base
from backend.commerce.accounts.models import User
from backend.commerce.catalog.models import Product
from backend.commerce.orders.models import ShopOrder


class ProductActivity(Base):
    __tablename__ = "product_activity"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    event_id: Mapped[UUID] = mapped_column(unique=True)
    product_id: Mapped[int] = mapped_column(ForeignKey(Product.id))
    shopper_id: Mapped[int | None] = mapped_column(ForeignKey(User.id))
    guest_session_id: Mapped[UUID | None]
    action: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DailyProductActivityActor(Base):
    __tablename__ = "daily_product_activity_actors"

    product_id: Mapped[int] = mapped_column(ForeignKey(Product.id), primary_key=True)
    utc_day: Mapped[date] = mapped_column(primary_key=True)
    action: Mapped[str] = mapped_column(Text, primary_key=True)
    actor_kind: Mapped[str] = mapped_column(Text, primary_key=True)
    actor_key: Mapped[str] = mapped_column(Text, primary_key=True)


class DailyProductPopularity(Base):
    __tablename__ = "daily_product_popularity"

    product_id: Mapped[int] = mapped_column(ForeignKey(Product.id), primary_key=True)
    utc_day: Mapped[date] = mapped_column(primary_key=True)
    unique_viewers: Mapped[int] = mapped_column(server_default="0")
    unique_cart_adders: Mapped[int] = mapped_column(server_default="0")
    valid_paid_orders: Mapped[int] = mapped_column(server_default="0")


class OrderProductContribution(Base):
    __tablename__ = "order_product_contributions"

    shop_order_id: Mapped[int] = mapped_column(ForeignKey(ShopOrder.id), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey(Product.id), primary_key=True)
    paid_utc_day: Mapped[date]


class ProductPopularityRanking(Base):
    __tablename__ = "product_popularity_rankings"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    scheduled_for: Mapped[datetime] = mapped_column(DateTime(timezone=True), unique=True)


class ProductPopularityRank(Base):
    __tablename__ = "product_popularity_ranks"
    __table_args__ = (UniqueConstraint("ranking_id", "position"),)

    ranking_id: Mapped[int] = mapped_column(ForeignKey("product_popularity_rankings.id", ondelete="CASCADE"), primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey(Product.id), primary_key=True)
    position: Mapped[int]
    score: Mapped[Decimal] = mapped_column(Numeric(32, 12))
