"""Pure capability matching and registry filters shared by discovery and selection."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .contracts import CapabilityMatch, RejectionCode
from .profile import CapabilitySupport, _key_order

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

    from .contracts import LLMRequirements, ModelFilter
    from .operations import ModelRecord
    from .profile import LLMProfile
    from .registry import _Entry


def _capability_matches(
    profile: LLMProfile, requirements: LLMRequirements
) -> tuple[CapabilityMatch, ...]:
    states = {item.id: item.support for item in profile.capabilities}
    accepted = {CapabilitySupport.DECLARED}
    if requirements.allow_inferred_capabilities:
        accepted.add(CapabilitySupport.INFERRED)
    return tuple(
        CapabilityMatch(id=item, support=support, matched=support in accepted)
        for item in sorted(requirements.capabilities | requirements.preferred_capabilities)
        for support in (states.get(item, CapabilitySupport.UNKNOWN),)
    )


def _filter_checks(
    record: ModelRecord, filters: ModelFilter
) -> Iterator[tuple[str, bool, RejectionCode]]:
    profile = record.profile
    if filters.groups:
        yield "groups", bool(filters.groups & profile.groups), RejectionCode.FILTER
    if filters.tags:
        yield "tags", filters.tags <= profile.tags, RejectionCode.FILTER
    if filters.providers:
        yield "providers", profile.provider in filters.providers, RejectionCode.FILTER
    if filters.lifecycles:
        yield "lifecycle_filter", record.lifecycle in filters.lifecycles, RejectionCode.FILTER


def _matching(entries: Iterable[_Entry], filters: ModelFilter) -> list[_Entry]:
    return sorted(
        (
            entry
            for entry in entries
            if all(passes for _, passes, _ in _filter_checks(entry.record, filters))
        ),
        key=lambda entry: _key_order(entry.record.profile.key),
    )
