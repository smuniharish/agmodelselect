"""Public errors with safe, machine-readable codes."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict


class ErrorCode(StrEnum):
    """Stable error codes for programmatic handling."""

    NOT_FOUND = "not_found"
    DUPLICATE = "duplicate"
    CONFLICT = "conflict"
    INVALID_CONTRACT = "invalid_contract"
    INVALID_TRANSITION = "invalid_transition"
    UNAVAILABLE = "unavailable"
    LIMIT_EXCEEDED = "limit_exceeded"
    TIMEOUT = "timeout"
    BUSY = "busy"
    BACKEND_FAILURE = "backend_failure"
    INVALID_OUTPUT = "invalid_output"
    CANCELLED = "cancelled"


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


class RetryableModelError(Exception):
    """A trusted adapter may signal a transient failure safe to retry if authorized."""


def failure(code: ErrorCode, message: str) -> AGModelSelectError:
    """Build an ``AGModelSelectError`` for ``code`` and ``message``."""
    return AGModelSelectError(ErrorInfo(code=code, message=message))
