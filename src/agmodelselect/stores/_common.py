"""Helpers shared by the durable metadata stores."""

from typing import Annotated

from pydantic import Field, StringConstraints

from ..contracts import ModelKey
from ..errors import AGModelSelectError, ErrorCode, failure

TableName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")]
Seconds = Annotated[float, Field(gt=0, le=300)]
DEFAULT_TABLE = "agmodelselect_models"


def key_columns(key: ModelKey) -> tuple[str, str]:
    """Return primary-key columns; an unversioned key is stored as ``""``."""
    # Identifiers are never empty, so "" cannot collide with a real version.
    return key.id, key.version if key.version is not None else ""


def unreachable(backend: str) -> AGModelSelectError:
    """Return a connection error that never includes connection details."""
    return failure(ErrorCode.BACKEND_FAILURE, f"{backend} metadata store is unreachable")
