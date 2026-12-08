from datetime import date, datetime
from uuid import UUID

from sqlalchemy import ARRAY, REAL, BigInteger, DateTime, ForeignKey, Identity, SmallInteger, Text, func, true
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


class SearchDocument(Base):
    __tablename__ = "search_documents"

    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    category_name: Mapped[str] = mapped_column(Text)
    brand: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str] = mapped_column(Text)
    product_version: Mapped[int] = mapped_column(BigInteger)
    category_version: Mapped[int] = mapped_column(BigInteger)
    active: Mapped[bool] = mapped_column(server_default=true())


class SearchIndexState(Base):
    __tablename__ = "search_index_state"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    generation: Mapped[int] = mapped_column(BigInteger)


class ProductTextEmbedding(Base):
    __tablename__ = "product_text_embeddings"

    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id"), primary_key=True)
    model_version: Mapped[str] = mapped_column(Text, primary_key=True)
    input_hash: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(ARRAY(REAL))


class SearchPhrase(Base):
    __tablename__ = "search_phrases"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    normalized_phrase: Mapped[str] = mapped_column(Text, unique=True)


class SearchSubmission(Base):
    __tablename__ = "search_submissions"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    phrase_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("search_phrases.id"))
    # Account tables are created by the catalog migration.
    shopper_id: Mapped[int | None] = mapped_column(BigInteger)
    query: Mapped[str] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SearchPhraseEmbedding(Base):
    __tablename__ = "search_phrase_embeddings"

    phrase_id: Mapped[int] = mapped_column(ForeignKey("search_phrases.id"), primary_key=True)
    model_version: Mapped[str] = mapped_column(Text, primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(ARRAY(REAL))


class DailySearchPhraseCount(Base):
    __tablename__ = "daily_search_phrase_counts"

    phrase_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("search_phrases.id"), primary_key=True)
    utc_day: Mapped[date] = mapped_column(primary_key=True)
    submissions: Mapped[int]


class ProcessedEvent(Base):
    __tablename__ = "processed_events"

    consumer: Mapped[str] = mapped_column(Text, primary_key=True)
    event_id: Mapped[UUID] = mapped_column(primary_key=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
