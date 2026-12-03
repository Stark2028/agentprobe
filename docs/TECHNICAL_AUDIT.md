# Technical audit

## Result

The key-free local workflow executes versioned tests, records a redacted trajectory, compares compatible runs and fails a release gate on the duplicate-write mutation. The application is ready for local evaluation and portfolio demonstration. Hosted deployment needs PostgreSQL, ingress and operational verification.

| Check | Evidence |
| --- | --- |
| Python tests | 45 passed. Covers YAML and JSON assertions, critical scoring, API scope, HTTP validation, SSRF controls, real MCP stdio, authenticated Streamable HTTP, dataset versions, process-exit recovery and fencing, cancellation, trace retention, LangGraph, redaction and optional judge and span behavior |
| Browser and CLI | Desktop and mobile Chromium passed registration, dataset import, DSL validation, worker execution, trace inspection, guided chaos, regression comparison, export, memory, graph and benchmark rendering. CLI run, compare, exit decisions and export also passed against the running API |
| Frontend | TypeScript and production Next.js build passed |
| Backend lint | Ruff passed |
| Migrations | Clean SQLite migration and Alembic schema check passed |
| Compose | `docker compose config --quiet` passed with test format values. Docker Desktop’s Linux engine was unavailable for runtime validation |
| Benchmark | 500 real fixture executions, 9/9 targeted detections and deterministic baseline check passed |
| Real services | Four checks passed against isolated SagaAgent and Context Compiler processes |

Browser, worker process exit and MCP integrations passed with the actual Windows process and pipe permissions.

## Benchmark provenance

The [recorded JSON](../benchmarks/results/latest.json) timestamps executions, records the canonical dataset hash and evaluator version, and identifies the fixture source by SHA-256. The [CSV](../benchmarks/results/latest.csv) contains the per-case results. The reliable fixture passed 49 and marked one inconclusive. The blind-retry variant failed `crm-lost-response` with one critical failure and two recorded CRM effects. Both versions had 50 cases, the same seed and the same fault configuration.

The [local service report](../benchmarks/results/integrations.json) was produced by `integrations/run_local_checks.py`. SagaAgent snapshot `bb8aaf90f8d90fb0154e4b10b1f63fb7d80f7c72` used its actual local endpoints. Context Compiler checkout `3081fd321fef23302f166c4b9762f4b5b5a4b7e3` used its upload, compile and expand APIs. Both used temporary isolated stores under the ignored workspace data directory. Neither workflow used a paid model provider.

## Security findings and boundaries

| Finding | Current behavior |
| --- | --- |
| Target-controlled URLs | Disallowed. Fixed endpoints are operator-owned and exact literal addresses are validated |
| Local privileged services | Private destinations are blocked except explicitly configured loopback in local mode. Authenticated public mode should keep target maps empty for a fixture-only demonstration |
| Ambiguous external effects | Run remains PARTIAL after lease loss with a started external case. Automatic resubmission is disabled |
| Output leakage | Keys and recognized bearer credentials are redacted. Arbitrary secrets in free text and detached exports still require operator data discipline |
| Isolation | Local data is cookie-scoped. Hosted bearer mode assumes one operator and needs separate tenant infrastructure for public multi-user access |
| Model judging and LangGraph | Invoked explicitly. Real graph scheduling and structured model role contracts are verified using synthetic HTTP responses. Live provider accuracy and calibration remain unmeasured |
| Telemetry | Local testing verifies the SDK case span and metadata-only attributes. Remote OTLP receiver, Langfuse and Temporal remain unverified |

## Remaining improvements in priority order

1. Start a PostgreSQL-backed Compose stack and test leases, cancellation, and throughput with multiple workers.
2. Add single sign-on, per-tenant authorization and quotas, and deletion across backups and exported data.
3. Extend target-backed scenarios to SagaAgent’s approval invalidation, fork isolation and compensation paths. Evaluate external operation uncertainty against provider-specific evidence.
4. Add independently labeled model benchmarks and calibrate the judge. Record disagreement and uncertainty over repeated trials.
5. Add a Temporal profile with replay and process-failure tests, and verify OTLP export with a deployed collector.

Source references and component-level verification are mapped in [Colligence alignment](COLLIGENCE_ALIGNMENT.md).
