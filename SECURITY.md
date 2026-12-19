# Security

Report vulnerabilities privately through the repository's
[security advisory form](https://github.com/smuniharish/agmodelselect/security/advisories/new).
Avoid posting credentials, private prompts, model output, or executable proof-of-concept code in a
public issue.

AGModelSelect is **not a sandbox or authorization service**. It does not import provider code,
inspect model methods, contact providers, or invoke model references. It reads `SelectableLLM`
properties and calls explicit custom policies supplied by the host; use trusted implementations.
Enforce access control in the application and independently verify governance evidence where required.

Keep credentials in SDK clients or a secret manager. Profile and evidence metadata reject common credential
field names, but cannot detect arbitrary secrets in strings; don't place secrets in identifiers,
descriptions, metadata, or recorded metric references. The core does not log models or third-party
exception messages. Decision output excludes live references and custom
metadata, but contains user-supplied IDs, observed metrics, and named provenance. Redact those when
needed. Treat registry exports as sensitive by default, and avoid logging validation inputs or
trusted callback exceptions in the host.
