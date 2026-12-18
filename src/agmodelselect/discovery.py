"""Pure metadata matching shared by listing, discovery, and evaluation."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .contracts import ModelFilter, ModelRecord, RejectionCode, RejectionReason, _key_order

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from pydantic import JsonValue

    from .registry import _Entry


def capability_ids(model: ModelRecord) -> frozenset[str]:
    """Return the capability identifiers declared by a model."""
    return frozenset(cap.id for cap in model.descriptor.capabilities)


def _json_equal(left: JsonValue, right: JsonValue) -> bool:
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            _json_equal(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            _json_equal(a, b) for a, b in zip(left, right, strict=True)
        )
    return type(left) is type(right) and left == right


def _filter_mismatches(
    model: ModelRecord, filters: ModelFilter
) -> Iterator[tuple[RejectionCode, str]]:
    desc = model.descriptor
    checks = (
        ("category", not filters.categories or desc.category in filters.categories),
        (
            "provider",
            not filters.providers or (desc.provider and desc.provider.name in filters.providers),
        ),
        (
            "framework",
            not filters.frameworks
            or (desc.framework and desc.framework.name in filters.frameworks),
        ),
        ("lifecycle", not filters.lifecycles or model.lifecycle in filters.lifecycles),
        ("tags", filters.tags <= desc.tags),
        (
            "metadata",
            all(
                key in desc.metadata and _json_equal(desc.metadata[key], value)
                for key, value in filters.metadata.items()
            ),
        ),
    )
    yield from ((RejectionCode.FILTER, name) for name, ok in checks if not ok)
    if filters.capabilities.required:
        for cap in sorted(filters.capabilities.required - capability_ids(model)):
            yield RejectionCode.CAPABILITY, cap
    if not desc.modalities.covers(filters.modalities):
        yield RejectionCode.MODALITY, "modalities"


def filter_rejections(model: ModelRecord, filters: ModelFilter) -> tuple[RejectionReason, ...]:
    """Return every filter mismatch for a model as rejection reasons."""
    return tuple(
        RejectionReason(code=code, field=field)
        for code, field in _filter_mismatches(model, filters)
    )


def matching(entries: Iterable[_Entry], filters: ModelFilter) -> list[_Entry]:
    """Return entries that pass ``filters``, sorted by model key."""
    return sorted(
        (
            entry
            for entry in entries
            if next(_filter_mismatches(entry.model, filters), None) is None
        ),
        key=lambda entry: _key_order(entry.model.descriptor.key),
    )
