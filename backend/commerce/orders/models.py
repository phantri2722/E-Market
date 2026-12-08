from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, DateTime, ForeignKey, ForeignKeyConstraint, Identity, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


class Checkout(Base):
    __tablename__ = "checkouts"
    __table_args__ = (UniqueConstraint("buyer_id", "confirmation_key"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    confirmation_key: Mapped[UUID]
    confirmation_fingerprint: Mapped[str] = mapped_column(Text)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ShopOrder(Base):
    __tablename__ = "shop_orders"
    __table_args__ = (UniqueConstraint("checkout_id", "shop_id"), UniqueConstraint("id", "checkout_id"))

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    checkout_id: Mapped[int] = mapped_column(ForeignKey("checkouts.id"))
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id"))
    status: Mapped[str] = mapped_column(Text, server_default="paid")
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (UniqueConstraint("shop_order_id", "product_id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    shop_order_id: Mapped[int] = mapped_column(ForeignKey("shop_orders.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    purchased_name: Mapped[str] = mapped_column(Text)
    purchased_unit_price: Mapped[int] = mapped_column(BigInteger)
    quantity: Mapped[int]


class Payment(Base):
    __tablename__ = "payments"

    checkout_id: Mapped[int] = mapped_column(ForeignKey("checkouts.id"), primary_key=True)
    amount: Mapped[int] = mapped_column(BigInteger)
    paid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PaymentAllocation(Base):
    __tablename__ = "payment_allocations"
    __table_args__ = (
        ForeignKeyConstraint(["shop_order_id", "checkout_id"], ["shop_orders.id", "shop_orders.checkout_id"]),
    )

    shop_order_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    checkout_id: Mapped[int] = mapped_column(ForeignKey("payments.checkout_id"))
    amount: Mapped[int] = mapped_column(BigInteger)
    reversed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
