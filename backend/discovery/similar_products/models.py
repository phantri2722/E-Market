from datetime import datetime
from uuid import UUID

from sqlalchemy import ARRAY, REAL, BigInteger, DateTime, ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.database import Base


class ProductImageEmbedding(Base):
    __tablename__ = "product_image_embeddings"

    image_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("product_images.id", ondelete="CASCADE"), primary_key=True)
    model_version: Mapped[str] = mapped_column(Text, primary_key=True)
    input_hash: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(ARRAY(REAL))


class ProductImageEmbeddingJob(Base):
    __tablename__ = "product_image_embedding_jobs"

    product_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("products.id", ondelete="CASCADE"), primary_key=True)
    model_version: Mapped[str] = mapped_column(Text, primary_key=True)
    image_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("product_images.id", ondelete="CASCADE"))
    input_hash: Mapped[str] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(server_default="0")
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None]
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[str | None] = mapped_column(Text)
