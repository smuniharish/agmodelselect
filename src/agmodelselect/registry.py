"""Concurrency-safe registry snapshots with separate opaque model references."""

from dataclasses import dataclass, replace
from datetime import datetime
from threading import RLock

from ._types import _validated_copy
from .errors import ErrorCode, failure
from .evidence import BenchmarkEvidence, EvidenceRecord
from .operations import (
    EvidenceAdmissionRequest,
    EvidenceReceipt,
    ModelGetResult,
    ModelRecord,
    ModelRegistrationRequest,
    ModelUnregistrationRequest,
    ModelUpdateRequest,
    RegisteredModel,
    RegistrySettings,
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
            revision=self.record.revision,
            model=self.model,
        )


def _expect(entry: _Entry, revision: int | None) -> None:
    if revision is not None and revision != entry.record.revision:
        raise failure(ErrorCode.CONFLICT, "Model revision does not match the expected revision")


class _ModelRegistry:
    def __init__(self, settings: RegistrySettings) -> None:
        self._entries: dict[ModelKey, _Entry] = {}
        self._lock = RLock()
        self._max_models = settings.max_models
        self._max_evidence = settings.max_evidence_records
        self._admission = settings.evidence_admission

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
        record = ModelRecord(profile=profile, lifecycle=Lifecycle.REGISTERED, revision=1)
        entry = _Entry(record, model)
        with self._lock:
            if key in self._entries:
                raise failure(ErrorCode.DUPLICATE, "Model key is already registered")
            if len(self._entries) >= self._max_models:
                raise failure(ErrorCode.LIMIT_EXCEEDED, "Registry model limit reached")
            self._entries[key] = entry
        return entry.registered_model()

    def get(self, key: ModelKey) -> ModelGetResult:
        entry = self.lookup(key)
        record = entry.public_record()
        return ModelGetResult(
            profile=record.profile,
            lifecycle=record.lifecycle,
            revision=record.revision,
            model=entry.model,
            evidence=tuple(item.model_copy(deep=True) for item in entry.history),
        )

    def update(self, request: ModelUpdateRequest) -> RegisteredModel:
        profile = _validated_copy(request.profile)
        key = profile.key
        with self._lock:
            current = self.lookup(key)
            _expect(current, request.expected_revision)
            entry = _Entry(
                ModelRecord(
                    profile=profile,
                    lifecycle=request.lifecycle or current.record.lifecycle,
                    revision=current.record.revision + 1,
                ),
                request.model if request.model is not None else current.model,
                current.history,
            )
            self._entries[key] = entry
        return entry.registered_model()

    def unregister(self, request: ModelUnregistrationRequest) -> ModelRecord:
        with self._lock:
            entry = self.lookup(request.key)
            _expect(entry, request.expected_revision)
            del self._entries[request.key]
        return ModelRecord(
            profile=entry.record.profile.model_copy(deep=True),
            lifecycle=Lifecycle.UNREGISTERED,
            revision=entry.record.revision,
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
        if self._admission is not None:
            self.lookup(key)
            admitted = self._admission.check(
                EvidenceAdmissionRequest(
                    key=key, evidence=tuple(item.model_copy(deep=True) for item in evidence)
                )
            )
            if not isinstance(admitted, bool):
                raise failure(ErrorCode.INVALID_OUTPUT, "Evidence admission must return a boolean")
            if not admitted:
                raise failure(ErrorCode.ADMISSION_DENIED, "Evidence admission policy denied")
        with self._lock:
            current = self.lookup(key)
            # Existing history is already ordered, so the stable sort is near-linear. Each
            # entry keeps an immutable tuple so snapshots taken by readers never change.
            combined = sorted((*current.history, *evidence), key=_observed_at)
            history = tuple(combined[-self._max_evidence :])
            self._entries[key] = replace(current, history=history)
        return EvidenceReceipt(
            key=key,
            appended=len(evidence),
            evicted=len(combined) - len(history),
            total=len(history),
        )


def _observed_at(record: EvidenceRecord) -> datetime:
    return record.observed_at
