# Security

Report vulnerabilities privately through the repository's
[security advisory form](https://github.com/smuniharish/agmodelselect/security/advisories/new).
Avoid posting credentials, private prompts, model output, or executable proof-of-concept code in a
public issue.

AGModelSelect is **not a sandbox**. Registered Python objects, callbacks, stores, and event sinks
run with the host process's permissions. Register trusted code only. User control over a descriptor
does not authorize importing or executing code; descriptors contain only metadata, never Python
objects or executable names resolved by the runtime. Direct execution by key and execution plans
are application decisions, not access-control primitives.

Keep credentials in SDK clients or a secret manager. Descriptor metadata rejects common credential
field names, but cannot detect arbitrary secrets in strings; don't place secrets in identifiers,
descriptions, metadata, or recorded metric references. The core does not log models, execution
payloads/results, or third-party exception messages by default. Frameworks and user callbacks may
have their own logging or telemetry and must be reviewed separately. Error serialization and debug
logging in the caller are the application's responsibility.
