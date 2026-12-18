# API reference for the agmodelselect skill

Import everything from `agmodelselect`; adapters live in
`agmodelselect.integrations`. Every operation takes exactly one request.
Contracts are frozen Pydantic models that reject unknown fields.

## Runtime operations

`ModelRuntime(config: RuntimeConfig | None = None)`;
`RuntimeConfig(store=None, evaluator=None, event_sink=None)`.

| Operation | Request | Result |
| --- | --- | --- |
| `register` | `ModelRegistrationRequest` | `ModelRegistrationResult` |
| `update` | `ModelUpdateRequest` | `ModelUpdateResult` |
| `unregister` | `ModelUnregistrationRequest` | `ModelUnregistrationResult` |
| `get` | `ModelGetRequest` | `ModelGetResult` |
| `list` | `ModelListRequest` | `ModelListResult` |
| `discover` | `ModelDiscoveryRequest` | `ModelDiscoveryResult` |
| `evaluate` | `ModelEvaluationRequest` | `ModelEvaluationResult` |
| `select` | `ModelSelectionRequest` | `ModelSelectionResult` |
| `execute` | `ModelExecutionRequest` | `ModelExecutionResult` |
| `aexecute` | `ModelExecutionRequest` | `ModelExecutionResult` |
| `astream` | `ModelStreamRequest` | `ModelOutput` |
| `check_health` | `ModelHealthCheckRequest` | `ModelHealthCheckResult` |
| `acheck_health` | `ModelHealthCheckRequest` | `ModelHealthCheckResult` |
| `transition` | `ModelLifecycleRequest` | `ModelLifecycleResult` |

`aexecute` and `acheck_health` are coroutines. `astream` returns an async
generator of `ModelOutput` chunks.

## Requests and results

| Contract | Required | Optional |
| --- | --- | --- |
| `ModelRegistrationRequest` | `descriptor` | `model`, `binding` |
| `ModelUpdateRequest` | `descriptor` | `model`, `binding`, `detach` |
| `ModelUnregistrationRequest` | `key` | |
| `ModelGetRequest` | `key` | |
| `ModelListRequest` | | `filters`, `offset`, `limit` |
| `ModelDiscoveryRequest` | | `filters`, `offset`, `limit`, `constraints`, `task` |
| `ModelEvaluationRequest` | `key` | `requirements` |
| `ModelSelectionRequest` | | `requirements`, `policy`, `fallback`, `candidate_limit` |
| `ModelExecutionRequest` | `input` | `key`, `plan`, `options` |
| `ModelStreamRequest` | `key`, `input` | `timeout` |
| `ModelHealthCheckRequest` | `key` | `timeout` |
| `ModelLifecycleRequest` | `key`, `state` | |
| `ModelRegistrationResult` | `model`, `execution_attached` | |
| `ModelUpdateResult` | `model`, `execution_attached`, `previous_lifecycle` | |
| `ModelUnregistrationResult` | `model` | |
| `ModelGetResult` | `model`, `execution_attached` | |
| `ModelListResult` | `models`, `total` | |
| `ModelDiscoveryResult` | `matches`, `total` | |
| `ModelEvaluationResult` | `model`, `evidence`, `rejections`, `eligible` | |
| `ModelSelectionResult` | `selected`, `alternatives`, `rejected`, `plan`, `strategy`, `explanation` | |
| `ModelExecutionResult` | `key`, `metadata` | `output`, `error`, `usage` |
| `ModelHealthCheckResult` | `model`, `previous`, `checked` | `error` |
| `ModelLifecycleResult` | `model`, `previous` | |

`ModelExecutionRequest` needs exactly one of `key` or `plan`.
`ModelExecutionResult` has exactly one of `output` or `error`.

## Shared contracts

| Contract | Required | Optional |
| --- | --- | --- |
| `ModelKey` | `id` | `version` |
| `ModelDescriptor` | `key`, `name`, `category` | `provider`, `framework`, `capabilities`, `modalities`, `metadata`, `requires_resources`, `tags`, `description`, `metrics` |
| `ModelRecord` | `descriptor`, `lifecycle` | |
| `ProviderMetadata` | `name` | `endpoint_region` |
| `FrameworkMetadata` | `name` | `version` |
| `Capability` | `id` | `categories`, `description`, `modalities`, `metadata` |
| `CapabilityRequirements` | | `required`, `optional` |
| `Modalities` | | `inputs`, `outputs` |
| `EvaluationMetric` | `metric`, `value`, `source` | `task`, `reference` |
| `ModelFilter` | | `categories`, `capabilities`, `providers`, `frameworks`, `modalities`, `lifecycles`, `tags`, `metadata` |
| `HardConstraints` | | `min_quality`, `max_cost`, `max_latency`, `max_memory`, `available_resources`, `require_healthy`, `require_execution`, `metric_sources` |
| `ModelRequirements` | | `filters`, `constraints`, `task` |
| `SelectionPolicy` | | `strategy`, `missing_metrics`, `weights` |
| `SoftPreferences` | | `quality`, `cost`, `latency`, `memory`, `capabilities` |
| `FallbackPolicy` | | `max_alternatives` |
| `ExecutionPlan` | `primary` | `alternatives` |
| `ExecutionTarget` | `key`, `revision` | |
| `CandidateScore` | `evaluation`, `score`, `rank` | |
| `DecisionEvidence` | `metrics`, `unknown_metrics`, `matched_optional_capabilities`, `execution_attached` | |
| `RejectionReason` | `code`, `field` | |
| `DiscoveryMatch` | `model`, `matched_capabilities`, `execution_attached` | |
| `ExecutionBinding` | | `executor`, `async_executor`, `streamer`, `health_check` |
| `ExecutionOptions` | | `timeout`, `max_attempts`, `idempotent`, `allow_fallback` |
| `ExecutionMetadata` | `attempts`, `used_fallback` | |
| `ExecutionAttempt` | `key`, `duration_seconds` | `error` |
| `ModelOutput` | `output` | `usage` |
| `Usage` | | `input_units`, `output_units`, `unit`, `cost_usd` |
| `ErrorInfo` | `code`, `message` | |

## Enumerations

| Enumeration | Values |
| --- | --- |
| `Category` | `language`, `reasoning`, `embedding`, `reranking` |
| `Modality` | `text`, `vector`, `json` |
| `StandardCapability` | `text.generate`, `text.reason`, `text.embed`, `text.rerank` |
| `Lifecycle` | `registered`, `validated`, `available`, `unavailable`, `degraded`, `disabled`, `unregistered` |
| `Metric` | `quality`, `cost`, `latency`, `memory` |
| `EvidenceSource` | `declared`, `estimated`, `measured` |
| `Strategy` | `best_quality`, `lowest_cost`, `lowest_latency`, `balanced`, `capability_first`, `weighted` |
| `MissingMetricPolicy` | `last`, `ignore`, `reject` |
| `RejectionCode` | `filter_mismatch`, `missing_capability`, `incompatible_modality`, `unavailable`, `health_not_confirmed`, `execution_not_attached`, `resource_unavailable`, `unknown_metric`, `metric_limit` |
| `ErrorCode` | `not_found`, `duplicate`, `conflict`, `invalid_contract`, `invalid_transition`, `unavailable`, `limit_exceeded`, `timeout`, `busy`, `backend_failure`, `invalid_output`, `cancelled` |

Custom capability IDs are lower-cased, dotted identifiers such as
`acme.tool-calling`; namespace them to avoid collisions.

## Errors

Control-plane failures (registry, lifecycle, health, adapter construction,
candidate limit) raise `AGModelSelectError`; read `error.info.code`. Invalid
request data raises Pydantic `ValidationError`. Execution returns errors in
`ModelExecutionResult.error` instead of raising. A model signals a
transient, retryable failure by raising `RetryableModelError`.
