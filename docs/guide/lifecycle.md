# Lifecycle and health

Registration is not health. A registered model is never assumed to be
healthy.

![Lifecycle: metadata-only registration starts at registered, an attached contract starts at validated; both can move to the health states available, degraded, or unavailable, or to disabled; any state can be unregistered](../assets/diagrams/lifecycle.png){ .diagram }

| State | Meaning |
| --- | --- |
| `registered` | Metadata only, or execution not yet validated |
| `validated` | A structurally supported execution contract is attached |
| `available` | An operator or health probe reports it healthy |
| `degraded` | Usable, with reduced health |
| `unavailable` | Not usable; always ineligible for selection |
| `disabled` | Taken out of service; always ineligible for selection |
| `unregistered` | The final state returned by `unregister` |

## Transitions

```python
runtime.transition(ModelLifecycleRequest(key=key, state=Lifecycle.AVAILABLE))
```

- `registered` and `validated` can move to `available`, `degraded`,
  `unavailable`, or `disabled`. `registered` can move to `validated` when an
  execution contract is attached.
- The three health states can move among themselves or to `disabled`.
- To re-enable a disabled model, move it to `registered`, or to `validated`
  if its execution contract is attached.

Any other transition fails with `invalid_transition`.

## Health probes

`check_health` and `acheck_health` call only an explicitly attached
`ExecutionBinding.health_check`. The probe receives the health request and
returns `available`, `degraded`, or `unavailable`. The default timeout is 5
seconds.

| Situation | Result |
| --- | --- |
| No probe attached, or the model is disabled | Reported as unchecked; the state doesn't change |
| The probe fails | A safe error; no new state is asserted |
| A concurrent update happened during the probe | Fails with `conflict`; the newer record is kept |

No default health check runs inference. Keep probes cheap.
