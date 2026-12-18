"""Safe, structured observability with no payloads or backend exception messages."""

import logging
from enum import StrEnum
from typing import Protocol

from .contracts import Contract, ModelKey
from .errors import ErrorCode

_LOGGER = logging.getLogger("agmodelselect")


class EventKind(StrEnum):
    """Structured lifecycle, selection, and execution event kinds."""

    REGISTERED = "model_registered"
    UPDATED = "model_updated"
    UNREGISTERED = "model_unregistered"
    DISCOVERED = "discovery_completed"
    EVALUATED = "evaluation_completed"
    SELECTED = "selection_completed"
    STARTED = "execution_started"
    COMPLETED = "execution_completed"
    FAILED = "execution_failed"
    FALLBACK_PLANNED = "fallback_planned"
    FALLBACK_USED = "fallback_used"
    HEALTH_CHANGED = "health_state_changed"


class Event(Contract):
    """Payload-free event carrying only identifiers, counts, and error codes."""

    kind: EventKind
    key: ModelKey | None = None
    count: int | None = None
    error: ErrorCode | None = None


class EventSink(Protocol):
    """Callable receiving events; failures are logged and never propagate."""

    def __call__(self, event: Event, /) -> None:
        """Handle one event."""


class _Events:
    def __init__(self, sink: EventSink | None) -> None:
        self._sink = sink

    def emit(self, event: Event) -> None:
        _LOGGER.debug("AGModelSelect event: %s", event.kind, extra={"agmodelselect": event})
        if self._sink is not None:
            try:
                self._sink(event)
            except Exception:  # pylint: disable=broad-exception-caught
                _LOGGER.warning("AGModelSelect event sink failed for %s", event.kind)
