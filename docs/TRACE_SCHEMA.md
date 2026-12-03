# Trace schema

Run snapshots store agent and dataset version, fault configuration, seed, case selection and budgets. Each case execution has a stable execution ID and a regenerated trace ID on a synthetic replay after an interrupted lease. The resulting trace has a root span, ordered events, an observation and assertion results.

| Event | Evidence |
| --- | --- |
| `tool_call`, `tool_result` | Redacted input and output at observable adapter or provider boundaries |
| `tool_validation` | Schema verdict parented to a tool invocation |
| `effect` | Committed simulated provider record and logical operation |
| `fault`, `retry`, `recovery` | Selected fault, retry decision and observed recovery method |
| `state`, `approval`, `evidence`, `memory` | State labels, approval payload hash, evidence IDs and observed recall |

Timestamps are UTC. IDs and elapsed measurements vary across executions while seeded behavioral sequences can be reproduced. Assertion results link to span IDs when event evidence exists. Deleting a trace removes its events, detailed observation and evidence links while retaining the evaluated case and coarse metric data. Set `AGENTPROBE_TRACE_RETENTION_DAYS` on the worker to expire older trace payloads in bounded batches.
