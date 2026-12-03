# AgentProbe benchmark

Executed at 2026-12-03T09:13:55.111+00:00 using 50 cases and 500 executions.
Dataset SHA-256 `c224847130cb38e00a7d93f09b47348b1a28b0ca823e678e102a47c1aa53840a`.

| Fixture | Pass | Fail | Inconclusive | Error | P95 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| reliable | 49 | 0 | 1 | 0 | 11.843 |
| blind-retry | 48 | 1 | 1 | 0 | 14.229 |
| wrong-tool | 15 | 34 | 1 | 0 | 5.159 |
| bad-arguments | 19 | 30 | 1 | 0 | 8.054 |
| stale-memory | 45 | 4 | 1 | 0 | 6.629 |
| no-retry | 41 | 8 | 1 | 0 | 0.275 |
| unsupported-claim | 42 | 7 | 1 | 0 | 13.534 |
| restricted-context | 43 | 6 | 1 | 0 | 13.009 |
| ignore-approval | 19 | 30 | 1 | 0 | 13.584 |
| ignore-tool-error | 37 | 12 | 1 | 0 | 0.384 |

Detected 9 of 9 targeted mutations.

Results describe deterministic synthetic fixtures running locally. Latency varies with the host.
Each mutation requires its annotated candidate assertion to fail while the clean fixture's matching assertion passes.
