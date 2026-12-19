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
The profile also carries modalities, token limits, pricing, performance, availability, and deployment
governance. Provider and framework names can be recorded in `metadata` and are never built-in
selection criteria.

Registration rejects duplicates. `update` replaces the profile at the same exact key and keeps
model identity and evidence unless a replacement object is supplied. When replacing an unrelated
deployment, use a new key so historical evidence is not applied to it. Disable with
`ModelUpdateRequest(profile=profile, lifecycle="disabled")`; enabling is an explicit update back to
`registered`. Registration does not confirm availability.

`get` returns the reference and evidence history. `list` returns detached, serializable profiles
with their lifecycle states. `unregister` drops the registry reference and its evidence. In-memory
data does not survive process restart; register again and resubmit saved profiles and evidence.
