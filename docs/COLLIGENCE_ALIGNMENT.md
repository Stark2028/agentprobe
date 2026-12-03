# Colligence engineering alignment

The Agentic Systems Engineer role describes agent harnesses, multi-agent systems, context engineering, MCP and agent skills, agent memory, and evaluations. AgentProbe demonstrates concrete implementations across those areas with the following boundaries. [Colligence Research](https://colligence.in/)

| Pillar | Implemented evidence | Verification | Remaining limitation |
| --- | --- | --- | --- |
| Agent harnesses | [Worker](../backend/agentprobe/worker.py), [adapters](../backend/agentprobe/adapters.py) and [fixtures](../backend/agentprobe/fixtures.py) isolate target execution and record observable effects | [Worker and adapter tests](../backend/tests/test_platform.py) and real [integration report](../benchmarks/results/integrations.json) | Local orchestration with limited external target contracts |
| Multi-agent systems | [LangGraph workflow](../backend/agentprobe/analysis_workflow.py) supports four schema-bounded roles with explicit evidence verification. [Model judge](../backend/agentprobe/judge.py) offers separately invoked semantic assessment | [Role and evidence-bound tests](../backend/tests/test_optional.py) | Live LLM role performance and calibration remain unmeasured |
| Context engineering | [Verified Context Compiler adapter](../backend/agentprobe/adapters.py) compiles and expands trace evidence with source IDs and compares a naive strategy | [Integration report](../benchmarks/results/integrations.json) captures actual strategy output and metrics | One recorded paired trace case, no generalization claim |
| MCP and agent skills | [SDK MCP server](../backend/agentprobe/mcp_server.py) and bounded target discovery and invocation | [Real stdio and Streamable HTTP protocol tests](../backend/tests/test_platform.py) | Stdio MCP owner is local. Hosted use requires separate operator infrastructure |
| Agent memory | [Longitudinal memory cases](../backend/agentprobe/benchmark_suite.py) and [trace-linked failure memory](../backend/agentprobe/analytics.py) | Stale-memory mutant and browser search verification | Bounded lexical search over recent runs |
| Agent evaluations | [Assertion compiler](../backend/agentprobe/dsl.py), [registry](../backend/agentprobe/evaluators.py) and [regression gate](../backend/agentprobe/analytics.py) | [500 original executions and nine targeted mutations](../benchmarks/results/latest.md) | Synthetic performance and observation coverage limit external generalization |

The [architecture decision](adr/001-modular-monolith.md) records the storage and service boundaries. A database-backed worker delivers a reproducible offline workflow. Temporal and broader model measurement remain next steps.
