# Benchmark laboratory

Execute `python -m benchmarks.run_benchmarks --verify` from the repository root with AgentProbe installed. The suite contains 50 cases covering output, tools, evidence, recovery, memory and policy. Each case specifies ground truth through typed assertions and simulated provider records. The benchmark executes the reliable fixture and nine mutated variants using seed 42.

A mutation counts as detected when its annotated case and assertion fail on the defective fixture and pass on the reliable control. The single intentionally inconclusive case tests evidence availability in an empty corpus. Fixture results do not estimate real-model performance or statistical significance.

| Report | Contents |
| --- | --- |
| [Markdown](../benchmarks/results/latest.md) | Readable observed results |
| [JSON](../benchmarks/results/latest.json) | Dataset and source hashes, runtime versions, assertions, flagship traces and comparison |
| [CSV](../benchmarks/results/latest.csv) | Per-execution verdicts and elapsed times |
| [Baseline](../benchmarks/baseline.json) | Fixed data identity and expected behavioral regression gate |

Run the [local integrations](INTEGRATIONS.md) separately. Their service calls, trace compression and simulated business records are distinct from the synthetic benchmark cohorts. No paid service data or fabricated performance claims appear in these measurements.
