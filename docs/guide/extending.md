# Extension guide

- **Integrate a model:** Register with composition or implement the two properties of
  [`SelectableLLM`](registration.md). Installing a framework does not change library behavior.
- **Supply a custom benchmark or performance aggregator:** Run it outside AGModelSelect, use an
  explicit scale and provenance, and [submit observational evidence](evidence.md).
- **Apply custom governance:** Write a `CustomPolicy` function against `PolicyRequest`. Use
  supplied metadata only if the policy explicitly needs it. Return `False` to reject a deployment.
  Exceptions from trusted callbacks propagate to the application; they are not treated as approvals.
- **Integrate external systems:** Send `decision.model_dump(mode="json")` to your own audit layer,
  or record it with the [AGXAI recorder](feedback.md#observability-with-agxai). Report
  execution results as [outcome feedback](feedback.md), and submit externally evaluated quality as
  `BenchmarkEvidence`. Configure Feedback Manager itself, for example its store or the
  [LearnWeave bridge](feedback.md#learning-with-learnweave), register
  `agmodelselect.FEEDBACK_TYPES` in its configuration, and pass it in
  `RegistrySettings(feedback_manager=...)`.
- **Restore process state:** Persist profiles and typed observations separately in your application.
  On startup, create or retrieve the actual clients yourself, register them with the saved
  profiles, and submit evidence to their exact keys. Do not serialize model clients.
