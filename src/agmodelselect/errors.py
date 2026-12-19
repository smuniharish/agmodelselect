"""Public errors with safe, machine-readable codes."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class ErrorCode(StrEnum):
    """Stable error codes for programmatic handling."""

    NOT_FOUND = "not_found"
    DUPLICATE = "duplicate"
    INVALID_CONTRACT = "invalid_contract"
    LIMIT_EXCEEDED = "limit_exceeded"
    INVALID_OUTPUT = "invalid_output"
    CONFLICT = "conflict"
    ADMISSION_DENIED = "admission_denied"
    FEEDBACK_UNAVAILABLE = "feedback_unavailable"
    FEEDBACK_REJECTED = "feedback_rejected"


class ErrorInfo(BaseModel):
    """Error code with a message that never contains backend details."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    code: ErrorCode
    message: str


class AGModelSelectError(Exception):
    """An operation failed; inspect ``info.code`` rather than parsing the message."""

    def __init__(self, info: ErrorInfo) -> None:
        self.info = info
        super().__init__(info.message)


def failure(code: ErrorCode, message: str) -> AGModelSelectError:
    """Build an ``AGModelSelectError`` for ``code`` and ``message``."""
    return AGModelSelectError(ErrorInfo(code=code, message=message))
