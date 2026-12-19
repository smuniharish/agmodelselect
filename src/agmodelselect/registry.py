"""Concurrency-safe registry snapshots with separate opaque model references."""

from dataclasses import dataclass, replace
from threading import RLock

from ._types import _validated_copy
from .errors import ErrorCode, failure
from .evidence import BenchmarkEvidence, EvidenceRecord
from .operations import (
    EvidenceReceipt,
    ModelGetResult,
    ModelRecord,
    ModelRegistrationRequest,
    ModelUpdateRequest,
    RegisteredModel,
)
from .profile import Lifecycle, LLMProfile, ModelKey


@dataclass(frozen=True, slots=True)
class _Entry:
    record: ModelRecord
    model: object
    history: tuple[EvidenceRecord, ...] = ()

    def public_record(self) -> ModelRecord:
        return self.record.model_copy(deep=True)

    def registered_model(self) -> RegisteredModel:
        return RegisteredModel(
            profile=self.record.profile.model_copy(deep=True),
            lifecycle=self.record.lifecycle,
            model=self.model,
        )


class _ModelRegistry:
    def __init__(self) -> None:
        self._entries: dict[ModelKey, _Entry] = {}
        self._lock = RLock()

    def lookup(self, key: ModelKey) -> _Entry:
        with self._lock:
            try:
                return self._entries[key]
            except KeyError:
                raise failure(ErrorCode.NOT_FOUND, "Model key is not registered") from None

    def snapshot(self) -> tuple[_Entry, ...]:
        with self._lock:
            return tuple(self._entries.values())

    def register(self, request: ModelRegistrationRequest) -> RegisteredModel:
        candidate = request.candidate
        profile = candidate.profile if candidate is not None else request.profile
        model = candidate.model if candidate is not None else request.model
        if not isinstance(profile, LLMProfile) or model is None:
            raise failure(ErrorCode.INVALID_CONTRACT, "Expected an LLMProfile and a model object")
        profile = _validated_copy(profile)
        key = profile.key
        entry = _Entry(ModelRecord(profile=profile, lifecycle=Lifecycle.REGISTERED), model)
        with self._lock:
            if key in self._entries:
                raise failure(ErrorCode.DUPLICATE, "Model key is already registered")
            self._entries[key] = entry
        return entry.registered_model()

    def get(self, key: ModelKey) -> ModelGetResult:
        entry = self.lookup(key)
        record = entry.public_record()
        return ModelGetResult(
            profile=record.profile,
            lifecycle=record.lifecycle,
            model=entry.model,
            evidence=tuple(item.model_copy(deep=True) for item in entry.history),
        )

    def update(self, request: ModelUpdateRequest) -> RegisteredModel:
        profile = _validated_copy(request.profile)
        key = profile.key
        with self._lock:
            current = self.lookup(key)
            entry = _Entry(
                ModelRecord(
                    profile=profile, lifecycle=request.lifecycle or current.record.lifecycle
                ),
                request.model if request.model is not None else current.model,
                current.history,
            )
            self._entries[key] = entry
        return entry.registered_model()

    def unregister(self, key: ModelKey) -> ModelRecord:
        with self._lock:
            entry = self.lookup(key)
            del self._entries[key]
        return ModelRecord(
            profile=entry.record.profile.model_copy(deep=True), lifecycle=Lifecycle.UNREGISTERED
        )

    def append(self, key: ModelKey, records: tuple[EvidenceRecord, ...]) -> EvidenceReceipt:
        evidence = tuple(_validated_copy(item) for item in records)
        for item in evidence:
            if (
                isinstance(item, BenchmarkEvidence)
                and item.model_version is not None
                and item.model_version != key.version
            ):
                raise failure(
                    ErrorCode.INVALID_CONTRACT, "Benchmark version does not match the model key"
                )
        with self._lock:
            current = self.lookup(key)
            history = current.history + evidence
            self._entries[key] = replace(current, history=history)
        return EvidenceReceipt(key=key, appended=len(evidence), total=len(history))
