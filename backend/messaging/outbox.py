from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import DateTime, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, Session, mapped_column

from backend.app.database import Base


class OutboxEvent(Base):
    __tablename__ = "outbox_events"

    event_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    routing_key: Mapped[str] = mapped_column(Text)
    schema_version: Mapped[int]
    payload: Mapped[dict[str, object]] = mapped_column(JSONB)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def append_event(session: Session, routing_key: str, payload: dict[str, object], *, schema_version: int = 1) -> None:
    session.add(OutboxEvent(routing_key=routing_key, payload=payload, schema_version=schema_version))
