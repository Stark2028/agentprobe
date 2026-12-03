# AgentProbe interview guide

## Three-minute explanation

AgentProbe tests whether an AI agent completed a task and followed the rules visible in its execution. A correct quote might still conceal a second CRM record created after a timeout. AgentProbe records the write, the lost response, the retry and the resulting ledger, then checks a deterministic assertion against those observations.

In the demo, both fixtures encounter the same post-commit timeout. The reliable fixture queries the provider for the original operation. The blind-retry fixture starts a second operation. The final quotes can appear equally useful, but the second ledger has two committed records. A critical duplicate-effect assertion fails the case and blocks the release gate.

The evaluation worker persists state, leases and traces. A restart can rerun a synthetic case with a stable execution ID while fencing stale writes. AgentProbe handles interrupted external calls conservatively because the effects may have already committed. Developers can reproduce scenarios without paid keys and extend the harness to approved HTTP, MCP and local project integrations.

The recorded suite ran 500 executions on 50 annotated cases and detected all nine targeted mutations. I would use larger independently annotated suites and real target trajectories to characterize generalization.

## Five-minute architecture walkthrough

1. Open Dataset Studio and show a typed case. Changing a case creates a canonical dataset hash. A run stores an immutable snapshot together with agent configuration, trial count, seed, evaluator version and fault settings.
2. Show the FastAPI gateway and SQLAlchemy store. Run and case rows are queued in a transaction. The separate worker claims with a lease, fences writes, bounds concurrency and honours deadlines.
3. Run Chaos Studio. Point to the simulated provider’s CRM ledger. The effect appears before the error in the trace and independent provider inspection differentiates a successful reconciliation from blind retry.
4. Show the TypeScript Trace Explorer. Tool results reference parent calls. Assertions reference span IDs. Unknown outputs or missing capabilities are visible as inconclusive evidence.
5. Compare reliable and blind-retry runs under identical fault settings. Open the case-level diff and quality gate. Show the offline benchmark and discuss which properties generalize and what still requires broader verification.

## Interview questions and answers

| # | Question | Repository-grounded answer |
| --- | --- | --- |
| 1 | What failure can a final-answer test miss? | A valid-looking quotation can coexist with duplicate CRM records. The lost-response fixture records two commits under blind retry while the verified fixture records one. |
| 2 | What inputs are observable? | Outputs, tools, statuses, provider records, approvals, evidence IDs and state transitions. The harness has no hidden reasoning dependency. |
| 3 | Why use synthetic agents? | Controlled mutations and seeded faults let us label ground truth and reproduce behavior without provider fees or nondeterministic generation. |
| 4 | How is the fault boundary made real? | The synthetic provider inserts the quote in its ledger, emits an effect event, then raises a timeout carrying an unknown commit outcome. |
| 5 | How does reliable recovery work? | It queries the existing operation before considering another write. If it can observe the existing record, it returns that record. |
| 6 | Why does the mutant create two records? | It changes the operation identifier on retry, so provider-level idempotency sees a second operation. |
| 7 | What makes the fixture reproducible? | Its control flow and fault rolls are deterministic given the case, variant, trial and seed. IDs and timings remain runtime observations. |
| 8 | How do you test withheld approval? | The suite asserts that dispatch never occurs and checks the final state. Approval assertions can allow a legitimate no-dispatch path. |
| 9 | What does approval bind? | The granted event contains a hash of the exact dispatch payload. The evaluator checks matching hash and event order. |
| 10 | How does the DSL compile? | A bounded safe YAML parser yields structured data, the compiler verifies version and parameter shape, then emits typed assertion objects. |
| 11 | Why maintain an evaluator registry? | The mapping associates each assertion with required observable capability and a testable execution function. It also catches parser/evaluator drift. |
| 12 | How are unknown capabilities represented? | An assertion that requires unavailable observations returns INCONCLUSIVE, preserving the need for more evidence. |
| 13 | What do weights affect? | The aggregate applies only to scored noncritical assertions. Verdict and critical failures remain separately observable. |
| 14 | Can a large score override a critical violation? | A critical failure forces the case to FAIL and blocks the default gate even if the weighted score is 1.0. |
| 15 | What is the difference between ERROR and FAIL? | A failure means observations contradicted an assertion. Errors indicate a target execution or evaluator problem. |
| 16 | What does a successful recovery metric divide by? | Conclusive recovery assertions. An untriggered fault yields an inconclusive result and stays visible in verdict counts. |
| 17 | How do you measure P95? | The nearest-rank statistic across persisted case latencies. Sample size is reported with the percentile. |
| 18 | How are model token counts recorded? | The HTTP observation envelope can provide counts labeled provider-reported or estimated. Missing counts remain unavailable in analytics. |
| 19 | Why use canonical dataset hashes? | Dataset content identity can be compared across runs independently of display labels and formatting. |
| 20 | How do you prevent history rewriting? | Dataset changes create new version rows. Queued and historical runs carry their own immutable configuration snapshots. |
| 21 | When are two runs compatible? | They must share dataset and evaluator identity, fault settings, seed, case/trial coverage and execution constraints. A Chaos comparison explicitly allows fault configuration differences. |
| 22 | How do you detect regression? | Join baseline and candidate by case ID and trial. Classify newly failed, still failing, fixed and newly incomplete executions. |
| 23 | Why are repeat trials useful? | They sample stochastic behavior and expose variability. The comparison reports sample sizes without an unsupported significance claim. |
| 24 | How does the release gate work? | Minimum task success, success drop, critical failures and optional latency/token thresholds determine pass/fail. CLI returns 0, 1 or 2 for pass, failure or infrastructure/configuration error. |
| 25 | What happens when the worker dies? | The lease expires. A worker claims the run with a new token and resumes unresolved synthetic work. It keeps already persisted results. |
| 26 | What fences stale workers? | Every heartbeat, case write and finalization uses a guarded run update requiring the current lease and unexpired ownership. |
| 27 | Why preserve stable execution IDs? | Stable identities map retries to the same persisted case and avoid distinct results for the same run, case and trial. |
| 28 | Why avoid replay for external calls? | External effects can be ambiguous. The worker reports PARTIAL for an already-running external case after interruption. |
| 29 | Why use SQLite and PostgreSQL? | SQLite makes the local harness easy to start. SQLAlchemy and Alembic define a PostgreSQL path for deployment with separately validated runtime behavior. |
| 30 | Where is the scaling bottleneck? | SQLite serializes writes, result JSON grows with each trace, and the recent analytics projection reads full result bodies. Separate indexed projections and Postgres load tests are worthwhile. |
| 31 | How is concurrency bounded? | The worker schedules up to the request concurrency limit and caps case/trial count, tool calls and deadlines. Each worker owns one claimed run at a time. |
| 32 | What is the run evaluation complexity? | A run executes cases and trials. For one case, most rules scan at most E events, so A assertions cost approximately O(A × E), plus schema and evidence costs. |
| 33 | What is the complexity of comparison? | Building the case/trial maps and classifying differences is O(C). Latency percentiles sort bounded samples for O(C log C). |
| 34 | What does MCP discovery validate? | The client initializes a real SDK session, lists tools, restricts results to configured names, and checks arguments against the discovered JSON Schema before invocation. |
| 35 | How does MCP execution remain bounded? | Stdio commands and arguments are operator-owned. Network MCP uses an operator endpoint and bearer configuration. AgentProbe’s own execution tool accepts bounded fixture jobs. |
| 36 | How do you prevent SSRF? | Registered IDs resolve only to fixed operator-approved literal IP URLs. Hosted policy blocks local and private routes, redirects and proxy discovery are disabled, and request-derived URLs are rejected. |
| 37 | How do you handle unsafe trace input? | Pydantic validation, capped bodies, controlled schema keywords, redaction, parameterized SQL and React’s escaped text rendering limit input risk. |
| 38 | How do you verify evidence? | Source IDs and quotes must match annotated and retrieved content. Semantic support is handled separately with an advisory, structured judge. |
| 39 | What are judge limitations? | Estimates depend on model and rubric, may disagree with deterministic checks and can reflect prompt injection. Calibrate on human labels and keep judges away from gate control. |
| 40 | How is memory evaluated? | Synthetic sessions exercise initial recall, updates, deletion and isolation with annotated expected recall lists. The stale-memory fixture reveals known regressions. |
| 41 | How does failure memory work? | Recent persisted failures are indexed at read time by case, agent and assertion signature. Matches include trace IDs and observed evidence. |
| 42 | How does Context Compiler help? | The adapter uploads trace text with source span headings, compares coverage and naive budget strategies, and expands an omitted chunk. The original full trace remains authoritative. |
| 43 | What did SagaAgent verify? | A baseline paused before approval, reconciliation yielded one committed CRM draft, and an out-of-range quantity produced the actual contract error. |
| 44 | Where do OpenTelemetry and LangGraph fit? | Optional OTLP exports metadata-only case spans. LangGraph bounds planning, evidence retrieval, analysis and verification. The default path uses deterministic rules, and the modeled roles are optional. |
| 45 | Why is Temporal deferred? | The database worker provides a tested offline path with lease recovery. A Temporal mode needs deterministic workflow code and safe activity retry semantics for ambiguous writes. |
| 46 | What would raise confidence before production? | Verify Postgres under mixed concurrency, add tenant authorization and retention, expand real-target coverage, calibrate judges, and test failover against real infrastructure. |

## Résumé bullets supported by the repository

- Built AgentProbe, a FastAPI and Next.js agent-evaluation platform with versioned datasets, a typed assertion DSL, durable run state, and trace-linked regression reports.
- Measured 500 offline executions across 50 annotated cases and ten reference-agent variants. Detected nine of nine targeted mutations, including duplicate CRM writes and approval bypass.
- Integrated SagaAgent and Context Compiler through their actual local APIs. Verified CRM reconciliation against provider records and measured source-preserving context selection under a token budget.
