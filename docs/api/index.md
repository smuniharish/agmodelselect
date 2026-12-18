# API reference

Import every core public name from `agmodelselect`; the optional framework
bridges live in `agmodelselect.integrations`, and explicit ecosystem adapters
live in `agmodelselect.integrations.ecosystem`. Contracts are frozen Pydantic
models that reject unknown fields.

| Page | Contents |
| --- | --- |
| [Runtime](runtime.md) | The entry point. Every operation takes exactly one request object. |
| [Registration and lifecycle](registration.md) | Requests and results for changing the registry. |
| [Discovery and matching](discovery.md) | Capabilities, modalities, filters, and discovery results. |
| [Evaluation and selection](selection.md) | Evidence, constraints, policies, decisions, and plans. |
| [Execution](execution.md) | Category contracts, bindings, options, and results. |
| [Persistence](persistence.md) | The metadata storage boundary. Runtime objects are never stored. |
| [Observability](observability.md) | Structured events and the sink protocol. |
| [Errors](errors.md) | Control-plane exceptions and normalized error information. |
| [Integrations](integrations.md) | Optional framework bridges. |
| [Ecosystem integrations](ecosystem.md) | AGXAI, feedback-manager, Resourcera, and Sufficiency Engine adapters. |

`ExecutionInput` and `ExecutionOutput` are unions of the category inputs and
outputs, discriminated by `category`.

## Operations

| `ModelRuntime` operation | Request | Result |
| --- | --- | --- |
| `register` | `ModelRegistrationRequest` | `ModelRegistrationResult` |
| `update` | `ModelUpdateRequest` | `ModelUpdateResult` |
| `unregister` | `ModelUnregistrationRequest` | `ModelUnregistrationResult` |
| `get` | `ModelGetRequest` | `ModelGetResult` |
| `list` | `ModelListRequest` | `ModelListResult` |
| `discover` | `ModelDiscoveryRequest` | `ModelDiscoveryResult` |
| `evaluate` | `ModelEvaluationRequest` | `ModelEvaluationResult` |
| `select` | `ModelSelectionRequest` | `ModelSelectionResult` |
| `execute` / `aexecute` | `ModelExecutionRequest` | `ModelExecutionResult` |
| `astream` | `ModelStreamRequest` | Async generator of `ModelOutput` |
| `check_health` / `acheck_health` | `ModelHealthCheckRequest` | `ModelHealthCheckResult` |
| `transition` | `ModelLifecycleRequest` | `ModelLifecycleResult` |

## Serialization

`model_dump_json()` serializes wire-safe contracts. Runtime model objects and
callables are excluded from registration, update, and adapter request
serialization. Serialized execution input and output can contain sensitive
data; don't log it. Mutating metadata from a result never changes the
registry. Use validated constructors for external data, not
`model_construct` or an unvalidated `model_copy(update=...)`.
