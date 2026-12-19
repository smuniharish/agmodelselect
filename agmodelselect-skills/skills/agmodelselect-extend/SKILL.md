---
name: agmodelselect-extend
description: Extend AGModelSelect with a SelectableLLM profile integration, a custom governance policy, or an external evidence source without introducing model invocation or framework dependencies.
metadata:
  version: "0.2.0.dev0"
---

# Extend AGModelSelect

- Prefer composition for existing models. For an explicit integration class, implement
  `SelectableLLM.profile` and `SelectableLLM.model` only. Do not assume provider internals.
- `CustomPolicy(id=..., check=...)` receives a `PolicyRequest` with a detached profile and evidence.
  Return a boolean. Do not invoke a model or query a provider from the policy.
- Run benchmarking and telemetry collection outside the library. Record provenance, timestamps, and
  comparable scales; submit evidence against the exact deployment key.
- Test that selection returns the exact original object and no credentials, framework import, or
  backend is required.

See the [extension guide](https://agmodelselect.readthedocs.io/en/latest/guide/extending/) for examples
and boundaries.
