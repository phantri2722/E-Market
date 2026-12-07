from sqlalchemy import ARRAY, REAL, BigInteger, ForeignKey, SmallInteger, Text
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
