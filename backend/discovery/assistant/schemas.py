from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from backend.commerce.catalog.schemas import PositiveDecimal, ProductSummary
from backend.commerce.orders.schemas import validate_bigint


class AssistantTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: Annotated[str, Field(min_length=1, max_length=1000)]


class AssistantRequest(BaseModel):
    """Stateless conversation: the client sends the turns so far, ending with the shopper's message."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"examples": [{
        "messages": [{"role": "user", "content": "Tôi cần tai nghe bluetooth dưới 500k"}],
    }]})

    messages: Annotated[list[AssistantTurn], Field(min_length=1, max_length=12)]
    max_price_vnd: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$"), AfterValidator(validate_bigint)] | None = None

    @model_validator(mode="after")
    def ends_with_shopper(self) -> Self:
        if self.messages[-1].role != "user":
            raise ValueError("The last message must come from the shopper")
        return self


class Suggestion(BaseModel):
    product: ProductSummary
    reasons: list[str] = Field(description="Explanations built only from current catalog fields.")


class AssistantReply(BaseModel):
    message: str
    needs_clarification: bool
    query: str = Field(description="Search phrase the assistant used.")
    max_price_vnd: PositiveDecimal | None = Field(description="Per-item cap applied to every suggestion.")
    suggestions: list[Suggestion]
    interpreter: Literal["rules", "claude"] = Field(description="Which interpreter extracted the constraints.")
