"""Shared validation for selection contracts."""

from datetime import UTC, datetime, timedelta
from typing import Annotated, TypeAlias

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
)

Identifier = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$")
]
CapabilityId = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=128,
        pattern=r"^[a-zA-Z][a-zA-Z0-9]*(?:[._-][a-zA-Z0-9]+)*$",
    ),
]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=256)]
Currency = Annotated[str, StringConstraints(to_upper=True, pattern=r"^[A-Za-z]{3}$")]
NonNegative = Annotated[float, Field(ge=0, allow_inf_nan=False)]
UnitInterval = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
TokenCount = Annotated[int, Field(strict=True, ge=0, le=10**12)]
TokenCapacity = Annotated[int, Field(strict=True, gt=0, le=10**12)]
Concurrency = Annotated[int, Field(strict=True, gt=0, le=10**12)]
PositiveDuration = Annotated[timedelta, Field(gt=timedelta(0))]
NonNegativeDuration = Annotated[timedelta, Field(ge=timedelta(0))]


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


UtcDatetime = Annotated[AwareDatetime, AfterValidator(_to_utc)]
"""A timezone-aware timestamp normalized to UTC; naive timestamps are rejected."""

_CREDENTIAL_KEYS = frozenset(
    {
        "apikey",
        "accesstoken",
        "authorization",
        "clientsecret",
        "password",
        "privatekey",
        "refreshtoken",
        "secretkey",
    }
)


def _noncredential_metadata(data: dict[str, JsonValue]) -> dict[str, JsonValue]:
    pending: list[JsonValue] = [data]
    while pending:
        node = pending.pop()
        if isinstance(node, dict):
            for key in node:
                normalized = "".join(char for char in key.casefold() if char.isalnum())
                if normalized in _CREDENTIAL_KEYS:
                    raise ValueError("credential fields are not allowed in metadata")
            pending.extend(node.values())
        elif isinstance(node, list):
            pending.extend(node)
    return data


Metadata: TypeAlias = Annotated[dict[str, JsonValue], AfterValidator(_noncredential_metadata)]


class Contract(BaseModel):
    """Validated request or response with frozen fields and redacted validation messages."""

    model_config = ConfigDict(
        extra="forbid", frozen=True, hide_input_in_errors=True, allow_inf_nan=False
    )


def _validated_copy[T: Contract](value: T) -> T:
    cls: type[T] = value.__class__
    return cls.model_validate(value.model_dump(warnings=False))
