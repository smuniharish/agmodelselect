# Discovery and capabilities

`list(ModelListRequest(...))` inventories deployments; disabled entries can be listed.
`discover(ModelDiscoveryRequest(...))` runs the same hard eligibility checks as selection and
returns matches without ranking. Both paginate in exact-key order. `ModelFilter(groups=...)` and
`ModelFilter(providers=...)` match any requested value; tags match all requested tags.

Use `LLMRequirements(capabilities=..., preferred_capabilities=...)` to distinguish hard
requirements from ranking preferences. Capabilities are lowercase identifiers (`team.coding` works
as well as `coding`). Candidate profiles attach a support state and optional metadata to each.

| Support | Eligibility and preference matching |
| --- | --- |
| `declared` | Matches |
| `inferred` | Matches only if the request sets `allow_inferred_capabilities=True` |
| `unsupported` | Does not match |
| `unknown`, including undeclared | Does not match |

Common IDs include `reasoning`, `coding`, `tool_calling`, `parallel_tool_calling`,
`structured_output`, `json_mode`, `vision`, `audio_input`, `audio_output`, `multimodal`,
`long_context`, `prompt_caching`, `streaming`, and `multilingual`. The package does not infer a
capability from a name, SDK, model method, or modality. `streaming` is a selection attribute, not a
runtime operation. Use `Modalities` separately to require specific input or output modalities.
