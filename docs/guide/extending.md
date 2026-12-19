# Extending

AGModelSelect has four extension points. None needs a framework.

| Extend | Implement | Configure with |
| --- | --- | --- |
| A model | `LanguageModel`, `EmbeddingModel`, or `RerankingModel`, or an `ExecutionBinding` | `ModelRegistrationRequest(model=...)` or `binding=...` |
| Capabilities | A namespaced `Capability` identifier, such as `acme.tool-calling` | The descriptor's `capabilities` |
| Evidence | `MetricEvaluator`: `MetricRequest` in, `MetricResult` out | `RuntimeConfig(evaluator=...)` |
| Storage | `MetadataStore` subclass, storing only `StoredModel` records | `RuntimeConfig(store=...)` |
| Observability | `EventSink`, receiving `Event`s | `RuntimeConfig(event_sink=...)` |

## A custom model

Any object with the category's method works. A minimal reranker:

```python
from agmodelselect import RankedDocument, RerankingInput, RerankingOutput


class WordOverlap:
    def rerank(self, request: RerankingInput) -> RerankingOutput:
        query = set(request.query.casefold().split())
        scores = sorted(
            (
                RankedDocument(index=index, score=len(query.intersection(doc.casefold().split())))
                for index, doc in enumerate(request.documents)
            ),
            key=lambda row: (-row.score, row.index),
        )
        return RerankingOutput(rankings=tuple(scores[: request.top_k]))
```

When a client has a different interface, write an `ExecutionBinding` instead
of changing the client:

```python
binding = ExecutionBinding(
    executor=lambda request: LanguageOutput(
        category=request.category, text=client.chat(request.prompt)
    ),
)
```

## Rules for extensions

- A `MetricEvaluator` uses the same units and task semantics as the core, and
  stays deterministic and bounded. It runs during `evaluate` and `select`.
- A `MetadataStore` never pickles model objects and never claims to restore
  them; reattachment is explicit (see [Persistence](persistence.md)).
- An `EventSink` must not log payloads or credentials.
- Don't leak framework types into descriptors or execution requests; convert
  them inside the binding.

The [`agmodelselect-extend` skill](../agent-skills/agmodelselect-extend.md)
provides tested templates for adapters and stores.
