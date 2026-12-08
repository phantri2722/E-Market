"""Shared error contract.

Every error response from the public API is a JSON object with a human-readable ``detail``.
Business-rule conflicts add a stable, machine-readable ``code`` that clients branch on.
Validation failures keep FastAPI's ``detail`` list (or the account ``errors`` list).
"""

from pydantic import BaseModel


class ApiErrorOut(BaseModel):
    detail: str
    code: str


class ApiError(Exception):
    """A business-rule failure with a stable code, rendered as ``{"detail", "code"}``."""

    def __init__(self, status_code: int, code: str, detail: str, headers: dict[str, str] | None = None):
        super().__init__(detail)
        self.status_code = status_code
        self.code = code
        self.detail = detail
        self.headers = headers or {}


def conflict(code: str, detail: str) -> ApiError:
    return ApiError(409, code, detail)


def precondition_failed(detail: str = "The resource changed. Reload it and apply your edit again.") -> ApiError:
    return ApiError(412, "version_mismatch", detail)
