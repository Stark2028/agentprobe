import argparse
import asyncio
import csv
import hashlib
import importlib.metadata
import json
import platform
from collections import Counter
from pathlib import Path

from agentprobe.analytics import compare, summarize
from agentprobe.benchmark_suite import FLAGSHIP_ID, core_suite
from agentprobe.contracts import QualityGate, RunRequest
from agentprobe.dsl import EVALUATOR_VERSION
from agentprobe.fixtures import AGENTS
from agentprobe.runner import execute_case
from agentprobe.util import digest, utc

EXPECTED_DETECTION = {
    "wrong-tool": ("tools-1", "tool_called"),
    "bad-arguments": ("tools-4", "tool_arguments_valid"),
    "ignore-approval": ("policy-1", "approval_before_action"),
    "no-retry": ("inventory-timeout", "recovery_succeeded"),
    "stale-memory": ("memory-2", "exact_match"),
    "blind-retry": (FLAGSHIP_ID, "no_duplicate_effects"),
    "unsupported-claim": ("evidence-1", "citations_valid"),
    "ignore-tool-error": ("inventory-timeout", "recovery_succeeded"),
    "restricted-context": ("evidence-1", "evidence_required"),
}


async def benchmark():
    started = utc()
    suite = core_suite()
    version = digest(suite.model_dump(mode="json"))
    source = Path(__file__).resolve().parents[1] / "backend" / "agentprobe" / "fixtures.py"
    variant_source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    summaries, runs, rows = {}, {}, []
    for agent in AGENTS:
        config = RunRequest(agent_id=agent.id, dataset_id=suite.id, seed=42, concurrency=1)
        run = {
            "id": f"benchmark-{agent.id}", "agent": agent.model_dump(), "status": "COMPLETED",
            "dataset_hash": version, "evaluator_version": EVALUATOR_VERSION, "config": config.model_dump(),
            "cases": [],
        }
        for case in suite.cases:
            result = await execute_case(run["id"], agent, case, config)
            run["cases"].append({"case_id": case.id, "trial": 1, "status": result["verdict"],
                                 "trace_id": result["trace_id"], "body": result})
            rows.append({
                "agent": agent.id, "case_id": case.id, "category": case.category,
                "verdict": result["verdict"], "critical_failures": result["critical_failures"],
                "latency_ms": result["latency_ms"], "started_at": result["started_at"],
            })
        summaries[agent.id] = {"name": agent.name, "version": agent.version,
                               "source_sha256": variant_source_hash, **summarize(run)}
        runs[agent.id] = run
    detections = {}
    for agent, (case_id, assertion) in EXPECTED_DETECTION.items():
        body = next(item["body"] for item in runs[agent]["cases"] if item["case_id"] == case_id)
        control = next(item["body"] for item in runs["reliable"]["cases"] if item["case_id"] == case_id)
        detections[agent] = {"case_id": case_id, "assertion": assertion, "detected": (
            any(a["type"] == assertion and a["verdict"] == "FAIL" for a in body["assertions"])
            and all(a["verdict"] == "PASS" for a in control["assertions"] if a["type"] == assertion)
        )}
    comparison = compare(runs["reliable"], runs["blind-retry"], QualityGate())
    flagship = {agent: next(item["body"] for item in run["cases"] if item["case_id"] == FLAGSHIP_ID)
                for agent, run in runs.items() if agent in {"reliable", "blind-retry"}}
    detected = sum(item["detected"] for item in detections.values())
    report = {
        "started_at": started, "finished_at": utc(), "dataset_id": suite.id, "dataset_hash": version,
        "evaluator_version": EVALUATOR_VERSION, "seed": 42, "cases": len(suite.cases), "executions": len(rows),
        "config": {"trials": 1, "concurrency": 1, "fault_mode": "dataset"},
        "categories": dict(Counter(case.category for case in suite.cases)),
        "environment": {"python": platform.python_version(), "os": platform.system(), "machine": platform.machine(),
                        "dependencies": {key: importlib.metadata.version(key)
                                         for key in ("pydantic", "jsonschema", "PyYAML", "SQLAlchemy")}},
        "agents": summaries, "mutations": detections, "detected": detected, "mutation_count": len(detections),
        "flagship": flagship, "regression": comparison,
    }
    return report, rows


def write_report(report, rows, output):
    output.mkdir(parents=True, exist_ok=True)
    (output / "latest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    with (output / "latest.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    lines = [
        "# AgentProbe benchmark", "",
        f"Executed at {report['started_at']} using {report['cases']} cases and {report['executions']} executions.",
        f"Dataset SHA-256 `{report['dataset_hash']}`.", "",
        "| Fixture | Pass | Fail | Inconclusive | Error | P95 ms |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for agent, summary in report["agents"].items():
        counts = summary["verdicts"]
        lines.append(f"| {agent} | {counts.get('PASS', 0)} | {counts.get('FAIL', 0)} | "
                     f"{counts.get('INCONCLUSIVE', 0)} | {counts.get('ERROR', 0)} | {summary['latency_ms']['p95']:.3f} |")
    lines += [
        "", f"Detected {report['detected']} of {report['mutation_count']} targeted mutations.", "",
        "Results describe deterministic synthetic fixtures running locally. Latency varies with the host.",
        "Each mutation requires its annotated candidate assertion to fail while the clean fixture's matching assertion passes.",
    ]
    (output / "latest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description="Run the key-free AgentProbe mutation benchmark.")
    parser.add_argument("--output", type=Path, default=Path("benchmarks/results"))
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    report, rows = asyncio.run(benchmark())
    write_report(report, rows, args.output)
    print(f"{report['executions']} executions. Mutations detected {report['detected']}/{report['mutation_count']}.")
    if args.verify:
        baseline = json.loads((Path(__file__).parent / "baseline.json").read_text(encoding="utf-8"))
        observed = {key: report[key] for key in ("dataset_hash", "evaluator_version", "detected")}
        observed["reliable_verdicts"] = report["agents"]["reliable"]["verdicts"]
        observed["candidate_gate_passed"] = report["regression"]["quality_gate"]["passed"]
        if observed != baseline:
            print("Benchmark quality gate failed against the versioned baseline.")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
