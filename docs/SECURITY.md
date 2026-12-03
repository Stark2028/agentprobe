# Security model

The default API and console bind to loopback. A fresh local session receives a random HTTP-only, SameSite=Strict cookie. Cookie-scoped writes require a prior session. Hosted mode requires a server bearer token of at least 32 ASCII characters. Treat that token as a single operator account. For public demos, put an authenticated HTTPS ingress in front of the console and restrict the workload to synthetic fixtures.

- HTTP targets must match an operator-managed ID with a fixed literal IP endpoint. HTTPS is mandatory for global unicast. Hosted mode blocks loopback, private, multicast and non-global destinations. Redirects and HTTP proxy environment variables are disabled. No model output decides the target destination.
- MCP stdio execution requires a server-side allowlist of absolute executable paths, fixed process arguments and tools. Hosted mode disables stdio target registration and execution. Authenticated Streamable HTTP uses the same endpoint restrictions as HTTP agents and its own allowed tool list.
- The DSL has a safe YAML loader, duplicate-key detection, no anchors, bounded input, and no arbitrary execution. JSON Schema forbids external references and user-defined regex patterns.
- Inputs, request bodies, worker budgets and response sizes are limited. The API enforces an address-based write rate. SQLAlchemy binds query parameters. The console renders trace fields as escaped text.
- Known credential keys and common bearer strings are redacted before trace persistence. Keep secrets out of agent input, uploaded datasets, model settings, traces and test fixtures. A deterministic redactor cannot recognize every secret embedded in ordinary prose.
- Deletion and opt-in worker retention remove trace payloads and detailed observations. Database backups, dataset snapshots, already exported artifacts and optional provider-side data require separate lifecycle controls.
- Optional model judging and model-based LangGraph analysis send bounded trace content to an explicitly configured service on request. LangGraph disables LangSmith tracing for the investigation. Optional OTLP sends identifiers and numeric metrics. These data transfers are disabled in an unconfigured install.

Persisted results are isolated by local owner. Hosted bearer mode is single-operator. Per-user SSO, tenant-level quotas, audit trails for administrative writes, and production secret management are follow-up work.
