import re
import unicodedata
from typing import Annotated, Literal

from email_validator import validate_email
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, SecretStr


def normalize_email(value: str) -> str:
    # Account IDs are email addresses. DNS deliverability is outside registration.
    return validate_email(value.strip(), check_deliverability=False).normalized.lower()


def normalize_login_email(value: str) -> str:
    # Seeded shop accounts use reserved addresses. Resolve them through the same
    # generic credential check as other accounts without buyer password access.
    value = value.strip()
    if re.fullmatch(r"[^@\s\x00]+@example\.invalid", value, re.IGNORECASE):
        return value.lower()
    return normalize_email(value)


def normalize_full_name(value: str) -> str:
    value = value.strip()
    if not 1 <= len(value) <= 100 or any(unicodedata.category(char) == "Cc" for char in value):
        raise ValueError("Enter a name from 1 to 100 characters")
    return value


Email = Annotated[str, Field(max_length=320), AfterValidator(normalize_email)]
LoginEmail = Annotated[str, Field(max_length=320), AfterValidator(normalize_login_email)]
FullName = Annotated[str, Field(max_length=320), AfterValidator(normalize_full_name)]
CurrentPassword = Annotated[SecretStr, Field(min_length=1, max_length=128)]
NewPassword = Annotated[SecretStr, Field(min_length=8, max_length=128)]
GooglePurpose = Literal["sign_in", "link"]


class AccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterRequest(AccountRequest):
    email: Email
    full_name: FullName
    password: NewPassword


class PasswordLoginRequest(AccountRequest):
    email: LoginEmail
    password: CurrentPassword


class ChangePasswordRequest(AccountRequest):
    current_password: CurrentPassword
    new_password: NewPassword


class GoogleChallengeRequest(AccountRequest):
    purpose: GooglePurpose


class GoogleCredentialRequest(AccountRequest):
    credential: Annotated[SecretStr, Field(max_length=8192)]


class GoogleChallengeResponse(BaseModel):
    nonce: str


Role = Literal["buyer", "seller", "admin"]


class BuyerProfile(BaseModel):
    """Profile of the signed-in account. Sellers and admins share the same shape."""

    id: str
    email: str
    full_name: str
    role: Role = "buyer"
    google_linked: bool


class BuyerSession(BaseModel):
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int
    user: BuyerProfile


class AccountError(BaseModel):
    detail: str


class FieldError(BaseModel):
    field: str
    code: str


class AccountValidationError(AccountError):
    errors: list[FieldError] = Field(default_factory=list)
