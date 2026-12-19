"""Public facade for model registration, evidence, and selection."""

from .contracts import (
    ModelDiscoveryRequest,
    ModelDiscoveryResult,
    ModelEvaluationRequest,
    ModelEvaluationResult,
    ModelListRequest,
    ModelListResult,
    ModelSelectionRequest,
    ModelSelectionResult,
)
from .discovery import _matching
from .evaluation import _evaluate
from .operations import (
    EvidenceReceipt,
    ModelGetRequest,
    ModelGetResult,
    ModelRecord,
    ModelRegistrationRequest,
    ModelUnregistrationRequest,
    ModelUpdateRequest,
    RecordEvidenceRequest,
    RefreshRequest,
    RegisteredModel,
)
from .registry import _ModelRegistry
from .selection import _select


class AGModelSelect:
    """Select from existing LLM deployments without invoking them."""

    def __init__(self) -> None:
        self._registry = _ModelRegistry()

    def register(self, request: ModelRegistrationRequest) -> RegisteredModel:
        """Register a model profile and its process-local reference."""
        return self._registry.register(request)

    def update(self, request: ModelUpdateRequest) -> RegisteredModel:
        """Update a deployment without deleting its observation history."""
        return self._registry.update(request)

    def unregister(self, request: ModelUnregistrationRequest) -> ModelRecord:
        """Remove a deployment and its history, releasing the registry reference."""
        return self._registry.unregister(request.key)

    def get(self, request: ModelGetRequest) -> ModelGetResult:
        """Retrieve an exact deployment, its model reference, and its evidence history."""
        return self._registry.get(request.key)

    def list(self, request: ModelListRequest) -> ModelListResult:
        """List profiles and lifecycle states without returning model references."""
        rows = _matching(self._registry.snapshot(), request.filters)
        return ModelListResult(
            models=tuple(
                entry.public_record()
                for entry in rows[request.offset : request.offset + request.limit]
            ),
            total=len(rows),
        )

    def discover(self, request: ModelDiscoveryRequest) -> ModelDiscoveryResult:
        """Find eligible deployments without ranking them."""
        matches = [
            result
            for entry in _matching(self._registry.snapshot(), request.filters)
            if (result := _evaluate(entry, request)).eligible
        ]
        return ModelDiscoveryResult(
            matches=tuple(matches[request.offset : request.offset + request.limit]),
            total=len(matches),
        )

    def evaluate(self, request: ModelEvaluationRequest) -> ModelEvaluationResult:
        """Evaluate one deployment; return eligibility, checks, and evidence."""
        return _evaluate(self._registry.lookup(request.key), request)

    def select(self, request: ModelSelectionRequest) -> ModelSelectionResult:
        """Rank eligible deployments and return the original model references."""
        return _select(self._registry.snapshot(), request)

    def record_evidence(self, request: RecordEvidenceRequest) -> EvidenceReceipt:
        """Append one externally supplied observation."""
        return self._registry.append(request.key, (request.evidence,))

    def refresh(self, request: RefreshRequest) -> EvidenceReceipt:
        """Append a batch of external evidence for one deployment, without external calls."""
        return self._registry.append(request.key, request.evidence)


ModelRuntime = AGModelSelect
