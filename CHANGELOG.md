# Changelog

All notable changes are listed here. The project follows
[semantic versioning](https://semver.org/).

## 0.1.0.dev0

- Added required integrations with AGXAI, feedback-manager, Resourcera, and
  Sufficiency Engine for selection provenance, measured quality feedback,
  resource-aware execution admission, and task-readiness assessment.
- Set the supported Python range to 3.12–3.14 and removed the CrewAI extra,
  whose Pydantic constraint conflicts with the required ecosystem packages.
- Added the in-memory model registry and the `MetadataStore` base class for
  metadata-only storage with revision compare-and-swap writes.
- Added durable SQLite, PostgreSQL (`postgres` extra), and Redis (`redis`
  extra) metadata stores in `agmodelselect.stores`.
- Added typed language, reasoning, embedding, and reranking categories, discovery, metric evidence, deterministic selection, and
  revision-bound fallback plans.
- Added sync and async execution, async streaming, health probes, and safe observability hooks.
- Added optional LangChain, Agno, and OpenAI 3.x bridges and runnable examples.
- Updated the optional OpenAI SDK extra to 3.x and the offline transport example to `httpx2`.
- Added the documentation site (Zensical, Read the Docs) with diagrams rendered to PNG.
- Added the `agmodelselect` and `agmodelselect-extend` Agent Skills.
