---
name: agmodelselect
description: Register existing LLM deployments, discover and evaluate candidates, select models using hard constraints and ranking preferences, and record external model evidence with AGModelSelect.
metadata:
  version: "0.2.0.dev0"
---

# AGModelSelect

1. Use `AGModelSelect()` and `ModelRegistrationRequest(profile=..., model=...)`. Keep the application's
   original object. Give each deployment an exact `model_id`, `version`, and `deployment`.
2. Set `LLMRequirements` capabilities, modalities, token estimates, and task benchmark. Use
   `SelectionConstraints` for limits that cannot be traded off. Never guess a price, capability,
   or benchmark result.
3. Use `discover` to find eligible deployments, `evaluate` for one deployment, or `select` for ranked
   candidates and explanations. Handle `selected is None` explicitly.
4. Hand `decision.selected.model` back to the application. Do not instruct AGModelSelect to invoke it.
5. Append external observations using `record_evidence` or `refresh`; raw observations do not
   become ranking aggregates automatically.

See the [user guide](https://agmodelselect.readthedocs.io/en/latest/guide/) for request contracts.
