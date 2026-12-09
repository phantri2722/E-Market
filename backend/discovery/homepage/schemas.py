from base64 import b64decode, urlsafe_b64encode
from binascii import Error as Base64Error
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from backend.commerce.catalog.schemas import ProductSummary
from backend.commerce.orders.schemas import validate_bigint

BigintId = Annotated[int, Field(gt=0, le=9_223_372_036_854_775_807)]
RecommendedMaxPrice = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,18})$"), AfterValidator(validate_bigint)]


class RecommendedPage(BaseModel):
    items: list[ProductSummary]
    next_offset: int | None
    total_count: int = Field(ge=0)
    mode: Literal["personalized", "catalog"]


class PopularPage(BaseModel):
    items: list[ProductSummary]
    next_cursor: str | None
    total_count: int = Field(ge=0)
    ranking_at: AwareDatetime | None


class PopularCursor(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    generation: BigintId | None
    position: Annotated[int, Field(gt=0, le=2_147_483_647)] | None
    product_id: BigintId

    @model_validator(mode="after")
    def check_position(self) -> Self:
        if self.generation is None and self.position is not None:
            raise ValueError("A catalog cursor has no rank position")
        return self

    def encode(self) -> str:
        return urlsafe_b64encode(self.model_dump_json().encode()).decode().rstrip("=")

    @classmethod
    def decode(cls, encoded: str) -> Self:
        try:
            return cls.model_validate_json(b64decode(encoded + "=" * (-len(encoded) % 4), altchars=b"-_", validate=True))
        except (Base64Error, ValidationError) as exc:
            raise ValueError("Invalid popularity cursor") from exc
