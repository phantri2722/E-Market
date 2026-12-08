from typing import Annotated, Literal, Self

from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.commerce.catalog.schemas import PositiveDecimal
from backend.commerce.orders.schemas import validate_bigint

ReviewStatus = Literal["published", "removed_by_author", "removed_by_admin"]
ReviewReason = Literal["spam", "offensive", "off_topic", "other"]
ProductReason = Literal["counterfeit", "prohibited", "misleading", "other"]
ReportStatus = Literal["open", "retained", "removed", "withdrawn"]
Rating = Annotated[int, Field(ge=1, le=5)]
ReviewBody = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)]
ReportDetails = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
DecimalId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)]


class RatingSummary(BaseModel):
    average: str | None = Field(description="Mean of published ratings with two decimals, or null when unrated.",
                                examples=["4.50"])
    count: int
    distribution: dict[str, int] = Field(description="Published rating counts keyed by star value 1–5.")


class PublicReview(BaseModel):
    id: PositiveDecimal
    rating: int
    body: str
    author_name: str = Field(description="First name and last initial only.")
    created_at: AwareDatetime
    edited: bool


class ProductReviewPage(BaseModel):
    summary: RatingSummary
    items: list[PublicReview]
    next_before_review_id: PositiveDecimal | None


class ReviewCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [
        {"order_id": "12", "product_id": "345", "rating": 5, "body": "Fits well and arrived quickly."},
    ]})

    order_id: DecimalId
    product_id: DecimalId
    rating: Rating
    body: ReviewBody = ""


class ReviewPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Rating | None = None
    body: ReviewBody | None = None

    @model_validator(mode="after")
    def has_change(self) -> Self:
        if not self.model_fields_set or any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Send a rating or body to change")
        return self


class BuyerReview(BaseModel):
    id: PositiveDecimal
    order_id: PositiveDecimal
    product_id: PositiveDecimal
    rating: int
    body: str
    status: ReviewStatus
    created_at: AwareDatetime
    updated_at: AwareDatetime


class BuyerReviewCollection(BaseModel):
    items: list[BuyerReview]


class ReviewReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: ReviewReason
    details: ReportDetails = ""


class ProductReportCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: ProductReason
    details: ReportDetails = ""


class ReportReceipt(BaseModel):
    id: PositiveDecimal
    status: ReportStatus
    created_at: AwareDatetime
