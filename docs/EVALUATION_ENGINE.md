# Evaluation engine

AgentProbe evaluates a final observation and an ordered list of events. Every registered assertion has an observation requirement and a deterministic evaluator. For example, a tool argument assertion requires both the call and an associated successful schema-validation event. Approval checks match the action and the hash of the dispatched payload.

- **PASS** or **FAIL** means available evidence supports the corresponding verdict.
- **INCONCLUSIVE** means necessary evidence was unavailable, or a recovery check had no recorded fault.
- **ERROR** indicates an evaluator or execution problem.
- **SKIPPED** marks an execution prevented by cancellation, an expired deadline or another terminal interruption.

The case’s weighted score averages scored, noncritical assertions. A critical failure fails the case regardless of its weighted score. An unresolved critical assertion blocks the default quality gate. Inconclusive cases remain visible in pass-rate denominators while each metric has its own applicable sample.

| Metric | Denominator |
| --- | --- |
| Case pass rate | All scheduled executions in the run |
| Task success | Executions with a recorded Boolean task-completion field |
| Tool correctness | Conclusive required-tool, order and argument assertions |
| Evidence coverage | Conclusive source and citation assertions |
| Recovery success | Conclusive recovery checks |
| Memory consistency | Resolved memory executions |
| Policy compliance | Conclusive approval, forbidden-tool and duplicate-effect checks |
| Latency | Executions that persisted a result, using nearest-rank P50/P95 |
| Tokens and cost | Executions with explicit observation fields, grouped by token provenance |

## Advisory semantic judge

Set `AGENTPROBE_JUDGE_URL`, `AGENTPROBE_JUDGE_MODEL`, and a server-side `AGENTPROBE_JUDGE_API_KEY` only if you want optional model assessment. Invoke `POST /api/traces/{trace_id}/judge` with a rubric. The request sends a bounded, redacted observation and asks for structured JSON with verdict, score, confidence, evidence and explanation. AgentProbe validates the shape and cited span IDs and reports disagreement with a conclusive deterministic verdict. The judge result is advisory and the original assertion results and gate are immutable.

The built-in judge supports the exact OpenAI Chat Completions endpoint or an approved literal-address OpenAI-compatible endpoint. Use a model that supports JSON-object output and `max_completion_tokens`. Calibrate with representative manual pass/fail labels using the helper in `judge.py`. Live provider accuracy, exposure to indirect prompt injection, and calibration quality depend on the deployed model and data.

Literal citation checks confirm that a supplied quote occurs in an annotated source and that the retrieved source matches. Semantic claim support and involuntary hallucination detection require separate evidence and assessment.

## Bounded failure analysis

Install `./backend[analysis]` for the optional LangGraph workflow. Call `POST /api/failures/{trace_id}/analyze?mode=graph` to run the planner, evidence collector, root-cause stage and verifier deterministically. The default API report uses the rules engine without LangGraph dependencies.

Select `mode=model` only when the model service is configured and the case may be shared with it. The four roles use distinct response schemas, tool access is confined to recorded trace evidence, and the verifier checks that cited spans belong to the selected evidence. It can request one expanded evidence pass. The graph has a fixed recursion limit and 45-second deadline. All reports are advisory and preserve the original deterministic result. Local tests execute the actual graph and substitute synthetic model responses at the HTTP boundary.
