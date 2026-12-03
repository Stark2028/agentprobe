# Project integrations

AgentProbe is an evaluation layer around independent targets. Start local instances with separate databases and synthetic records. The integration harness launches the actual services, runs typed cases through the AgentProbe adapter and records observations in [integrations.json](../benchmarks/results/integrations.json).

## Reproduce the local check

Install each reference project according to its own setup instructions. With both checkouts available, run the following command from AgentProbe. Use each checkout’s Python environment and keep ports 8041 and 8042 available.

```powershell
.\.venv\Scripts\python.exe -m integrations.run_local_checks `
  --saga 'C:\path\to\saga-agent' `
  --saga-python 'C:\path\to\saga-agent\.venv\Scripts\python.exe' `
  --context 'C:\path\to\context-compiler' `
  --context-python 'C:\path\to\context-compiler\.venv\Scripts\python.exe'
```

The harness creates fresh stores under `.agentprobe/integration/` and stops both services when finished. Either integration can run on its own. When both run, the Context Compiler case includes the actual lost-response SagaAgent trace output.

## SagaAgent

The adapter uses `POST /api/runs` for an approved synthetic quotation and for an out-of-range quantity. The lost-response test uses `POST /api/chaos/scenarios/rfq_01` with SagaAgent’s own supported `drop_response_after_write_on_step` flag, reconciles with `POST /api/runs/{id}/resume`, and reads `GET /api/runs/{id}/trace` for state and provider records. The CSV and JSON benchmark of in-process fixtures are independent of these calls. [SagaAgent source](https://github.com/Stark2028/saga-agent)

| Verified scenario | Measured observation |
| --- | --- |
| Baseline | Awaiting human approval with one draft quote |
| Lost CRM response | Reconciliation reaches awaiting approval with one CRM quote |
| Invalid inventory quantity | HTTP 422 and the source-defined `INVALID_QUANTITY` rejection |

The adapter leaves dispatch approval to SagaAgent’s human-review mechanism. Replay forks, revision invalidation, compensation failure and SagaAgent process crash tests remain outside this adapter’s verified scenario set.

## Context Compiler

The adapter uploads a synthetic or redacted trace document with `POST /api/documents/upload`, calls `POST /api/context/compile` within the returned session, and optionally recovers a manifest entry with `POST /api/context/expand`. Full trace evidence remains available for deterministic evaluation. [Context Compiler source](https://github.com/Stark2028/context-compiler)

The recorded paired check measured 4,835 original context tokens, 384 tokens for coverage selection and 540 for naive truncation. Coverage retained the annotated recovery phrase and recovered an omitted chunk. The naive output omitted the annotated phrase. These are observations from one local case. Input serialization and latency can vary on a rerun.

## Register a running service

Set the same `AGENTPROBE_HTTP_ENDPOINTS` JSON map in the API and worker processes. Configure isolated services before registering target IDs.

```powershell
$env:AGENTPROBE_HTTP_ENDPOINTS = '{"saga-local":{"url":"http://127.0.0.1:8041"},"context-local":{"url":"http://127.0.0.1:8042"}}'
```

Register an agent of kind `saga` or `context` with the matching target ID. Run Saga cases with input `{"scenario":"baseline"}`, `{"scenario":"crm-lost-response"}` or `{"scenario":"invalid-inventory"}` and use `fault_mode: "off"` in AgentProbe. The lost-response scenario is controlled by the isolated SagaAgent provider simulation.

Context cases accept `document`, `query`, `token_budget`, `compare_strategies`, `evidence_phrases` and `recover_omitted`. Alternatively, call `POST /api/traces/{trace_id}/compile` with the registered `agent_id` and a query to upload a bounded serialization of the existing trace. Returned chunk and span identifiers preserve the link to source observations.
