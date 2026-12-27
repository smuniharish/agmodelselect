# Registration, profiles, and deployments

Use `ModelRegistrationRequest(profile=profile, model=existing_model)` to register by composition.
There is no required model method or framework type. The object is never serialized or copied.

Use inheritance if your own wrapper already owns the profile and model:

```python
from agmodelselect import AGModelSelect, LLMProfile, ModelRegistrationRequest, SelectableLLM


class ProfiledModel(SelectableLLM):
    def __init__(self, profile: LLMProfile, model: object) -> None:
        self._profile = profile
        self._model = model

    @property
    def profile(self) -> LLMProfile:
        return self._profile

    @property
    def model(self) -> object:
        return self._model


runtime = AGModelSelect()
client = object()
profile = LLMProfile(model_id="assistant", name="Assistant", version="v1", deployment="eu")
runtime.register(ModelRegistrationRequest(candidate=ProfiledModel(profile, client)))
```

`model_id`, `version`, and `deployment` form the exact key (`profile.key`). Register each deployment
independently, even if it shares weights or a name with another. `groups` are logical pools such as
`production` or `low-cost`; `tags` are independent labels. Update either through a profile update.

## Profile fields

Only `model_id` and `name` are required. Everything else is optional, and an omitted value is
unknown: it never satisfies a requirement that depends on it.

| Field | Describes | Used by |
| --- | --- | --- |
| `provider`, `description` | Who serves the deployment and what it is for | `ModelFilter(providers=...)`; descriptions are returned with records |
| `knowledge_cutoff` | Training data cutoff date | `LLMRequirements(min_knowledge_cutoff=...)` |
| `capabilities`, `modalities` | What the deployment can do | [Capability and modality checks](discovery.md) |
| `context_window`, `max_output_tokens` | Token limits | [Context checks](evaluation.md#context-and-output) |
| `generation` | Configured reasoning effort, thinking budget and sampling settings | [Generation checks](evaluation.md#generation-settings) |
| `pricing` | Token rate card | [Cost estimates and budgets](evaluation.md#pricing) |
| `performance`, `benchmarks` | Declared latency, throughput and benchmark scores | [Evidence](evidence.md) |
| `availability`, `limits` | Declared status, location, data classes and concurrency | Availability and governance checks |
| `metadata` | Anything else, as JSON | Returned with records and passed to custom policies; excluded from decision evidence |

A profile is plain data, so it can be loaded from JSON or YAML:

```python
from agmodelselect import LLMProfile

profile = LLMProfile.model_validate(
    {
        "model_id": "claude-sonnet",
        "name": "Claude Sonnet",
        "version": "2026-09",
        "provider": "anthropic",
        "description": "Long-document analysis with extended thinking.",
        "knowledge_cutoff": "2026-03-01",
        "context_window": 1_000_000,
        "max_output_tokens": 64_000,
        "capabilities": [{"id": "reasoning"}, {"id": "tool_calling"}],
        "generation": {"reasoning_effort": "high", "reasoning_budget_tokens": 16_000},
        "benchmarks": [
            {
                "benchmark": "gpqa-diamond",
                "score": 0.84,
                "source": "declared",
                "reference": "model-card",
                "observed_at": "2026-09-01T00:00:00Z",
            },
            {
                "benchmark": "contract-eval",
                "task": "contract-review",
                "score": 91,
                "scale_max": 100,
                "source": "measured",
                "reference": "eval-lab",
                "observed_at": "2026-10-15T00:00:00Z",
                "sample_size": 400,
            },
        ],
    }
)
```

The values above are illustrative; record your own deployment's facts. A benchmark's
`model_version`, when set, must equal the profile `version`. Never store credentials in a profile:
`metadata` rejects keys such as `api_key` and `password`.

## Lifecycle

Registration rejects duplicates and fails with `limit_exceeded` once
`RegistrySettings.max_models` deployments (default 10,000) are registered. Each record carries a
`revision` that starts at 1 and increments on every update; evidence appends do not change it.
`update` replaces the profile at the same exact key and keeps model identity and evidence unless a
replacement object is supplied. Pass `expected_revision` to `update` or `unregister` to reject the
write with `conflict` if someone else changed the deployment since you read it. When replacing an unrelated
deployment, use a new key so historical evidence is not applied to it. Disable with
`ModelUpdateRequest(profile=profile, lifecycle="disabled")`; enabling is an explicit update back to
`registered`. Registration does not confirm availability.

`get` returns the reference and the bounded evidence history (see
[retention](evidence.md#retention)). `list` returns detached, serializable profiles
with their lifecycle states. `unregister` drops the registry reference and its evidence. In-memory
data does not survive process restart; register again and resubmit saved profiles and evidence.
