# Benchmarks

The opt-in benchmark registers metadata-only descriptors, discovers a
capability present in half the registry (returning a 25-result page), and
selects across the same registry while returning evidence for eligible and
rejected entries.

Measured on Windows, CPython 3.12.16, Intel Core Ultra 7 265HX:

| Entries | Registration total | Discovery median | Selection median |
| ---: | ---: | ---: | ---: |
| 1,000 | 142 ms | 22 ms | 43 ms |
| 10,000 | 1,163 ms | 627 ms | 854 ms |

Discovery and selection values are medians of five runs. These are local
observations, not latency guarantees. The default store snapshots all
descriptors for a query and has no indexes; a custom `MetricEvaluator` adds
its own latency.

Measure on your hardware:

```bash
uv run pytest -m benchmark -s tests/performance
```
