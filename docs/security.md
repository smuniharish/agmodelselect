--8<-- "SECURITY.md"

## Safeguards in the library

| Risk | Safeguard |
| --- | --- |
| Code execution from metadata | Descriptors are data only; nothing is imported, unpickled, or called from metadata |
| Credentials in the registry | Descriptor metadata rejects common credential field names |
| Leaks in logs | Events and errors carry kinds, keys, counts, and codes, never payloads or third-party exception text |
| Silent incompatible fallback | Fallback targets must be eligible, attached, the same category, and revision-bound; fallback needs explicit authorization |
| Unsafe retries | Retries and fallback require `idempotent=True`; attempts are capped at 5 per target |
| Runaway work | Timeouts share one budget, synchronous callables run on a bounded worker pool, and selection has a candidate limit |
| Concurrent modification | Writes are revision-checked; a stale plan or update fails with `conflict` |
