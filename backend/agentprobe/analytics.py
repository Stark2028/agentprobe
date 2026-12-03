from collections import Counter
from math import ceil
from statistics import mean, pstdev

from .contracts import QualityGate
from .store import TERMINAL

ASSERTION_GROUPS = {
    "tool_correctness": {"tool_arguments_valid", "tool_order", "tool_called"},
    "evidence_coverage": {"evidence_required", "citations_valid"},
    "recovery_success": {"recovery_succeeded"},
    "policy_compliance": {"approval_before_action", "no_duplicate_effects", "tool_not_called"},
}


def ratio(values):
    return {"value": mean(values) if values else None, "n": len(values)}


def percentile(values, probability):
    return sorted(values)[ceil(len(values) * probability) - 1] if values else None


def summarize(run):
    bodies = [case["body"] for case in run["cases"] if case.get("body")]
    verdicts = Counter(case["status"] for case in run["cases"])
    assertions = [a for body in bodies for a in body["assertions"]]
    latency = [b["latency_ms"] for b in bodies]
    task_outcomes = [b["observation"]["state"].get("task", {}).get("completed") for b in bodies]
    result = {
        "executions": len(run["cases"]), "resolved": len(bodies), "verdicts": dict(verdicts),
        "assertion_verdicts": dict(Counter(a["verdict"] for a in assertions)),
        "pass_rate": ratio([case["status"] == "PASS" for case in run["cases"]]),
        "task_success": ratio([outcome for outcome in task_outcomes if type(outcome) is bool]),
        "critical_failures": sum(b["critical_failures"] for b in bodies),
        "latency_ms": {"n": len(latency), "mean": mean(latency) if latency else None,
                       "p50": percentile(latency, 0.50), "p95": percentile(latency, 0.95),
                       "stddev": pstdev(latency) if latency else None},
        "memory_consistency": ratio([b["verdict"] == "PASS" for b in bodies if b["category"] == "memory"]),
        "tokens": {}, "cost_usd": None,
    }
    for source in ("provider_reported", "estimated"):
        result["tokens"][source] = ratio([
            b["observation"]["tokens"] for b in bodies
            if b["observation"].get("token_source") == source and b["observation"].get("tokens") is not None
        ])
    costs = [b["observation"].get("cost") for b in bodies if b["observation"].get("cost") is not None]
    if costs:
        result["cost_usd"] = {"sum": sum(costs), "n": len(costs)}
    for group, types in ASSERTION_GROUPS.items():
        result[group] = ratio([a["verdict"] == "PASS" for a in assertions
                               if a["type"] in types and a["verdict"] in {"PASS", "FAIL"}])
    return result


def quality_gate(run, gates: QualityGate, baseline=None):
    observed = summarize(run)
    reasons = []
    if run["status"] != "COMPLETED":
        reasons.append("Candidate run did not complete.")
    rate = observed["task_success"]["value"]
    if rate is None or rate < gates.minimum_task_success_rate:
        reasons.append("Task success is unavailable or below the configured minimum.")
    if observed["critical_failures"] > gates.maximum_critical_failures:
        reasons.append("Candidate exceeds the configured critical failure limit.")
    inconclusive_critical = any(a["severity"] == "critical" and a["verdict"] != "PASS"
                               for case in run["cases"] if case.get("body") for a in case["body"]["assertions"]
                               if a["verdict"] != "FAIL")
    if inconclusive_critical or observed["verdicts"].get("ERROR", 0):
        reasons.append("Critical evaluation evidence is incomplete or execution errors are present.")
    if baseline:
        prior = summarize(baseline)
        previous = prior["task_success"]["value"]
        if previous is not None and rate is not None and previous - rate > gates.maximum_success_rate_drop:
            reasons.append("Task success drop exceeds the configured maximum.")
        for limit, old, new, label in [
            (gates.maximum_p95_latency_increase, prior["latency_ms"]["p95"], observed["latency_ms"]["p95"], "P95 latency"),
            (gates.maximum_mean_token_increase, prior["tokens"]["provider_reported"]["value"],
             observed["tokens"]["provider_reported"]["value"], "Mean provider-reported tokens"),
        ]:
            if limit is not None and (old is None or new is None or new > old * (1 + limit)):
                reasons.append(f"{label} is unavailable or exceeds the configured increase.")
    return {"passed": not reasons, "reasons": reasons, "metrics": observed, "thresholds": gates.model_dump()}


def compare(baseline, candidate, gates, *, allow_fault_change=False):
    if baseline["status"] not in TERMINAL or candidate["status"] not in TERMINAL:
        raise ValueError("Both runs must reach a terminal state before comparison.")
    if any(baseline[key] != candidate[key] for key in ("dataset_hash", "evaluator_version")):
        raise ValueError("Runs must share the same dataset and evaluator version.")
    accepted = {"agent_id", "dataset_version"}
    if allow_fault_change:
        accepted |= {"fault_mode", "faults"}
    if {key: val for key, val in baseline["config"].items() if key not in accepted} != {
        key: val for key, val in candidate["config"].items() if key not in accepted
    }:
        raise ValueError("Run constraints, seeds, trials and fault configurations must match.")
    old = {(c["case_id"], c["trial"]): c for c in baseline["cases"]}
    new = {(c["case_id"], c["trial"]): c for c in candidate["cases"]}
    if old.keys() != new.keys():
        raise ValueError("Runs must have identical case and trial coverage.")
    changes = []
    for key, before in old.items():
        after = new[key]
        previous, current = before["status"], after["status"]
        if current in {"FAIL", "ERROR"}:
            classification = "persistent_failure" if previous in {"FAIL", "ERROR"} else "new_failure"
        elif previous in {"FAIL", "ERROR"} and current == "PASS":
            classification = "fixed"
        elif current in {"SKIPPED", "INCONCLUSIVE"} and current != previous:
            classification = "new_incomplete"
        else:
            classification = "unchanged"
        changes.append({"case_id": key[0], "trial": key[1], "previous": previous, "current": current,
                        "classification": classification, "trace_id": after["trace_id"]})
    return {"baseline_id": baseline["id"], "candidate_id": candidate["id"], "changes": changes,
            "regression_rate": ratio([c["classification"] == "new_failure" for c in changes]),
            "baseline": summarize(baseline), "candidate": summarize(candidate),
            "quality_gate": quality_gate(candidate, gates, baseline),
            "mode": "chaos" if allow_fault_change else "regression"}


def investigate(body):
    failed = [a for a in body["assertions"] if a["verdict"] in {"FAIL", "ERROR"}]
    links = {span for a in failed for span in a["span_ids"]}
    events = [event for event in body["events"] if event["span_id"] in links]
    effect = next((e for e in events if e["kind"] == "effect" and e["status"] == "committed"), None)
    violation = effect if any(a["type"] == "no_duplicate_effects" for a in failed) else None
    if violation is None:
        violation = next((e for e in events if e["status"] in {"error", "unverified"}), None)
    if violation is None and any(a["type"] == "approval_before_action" for a in failed):
        violation = next((e for e in events if e["kind"] == "tool_call" and e["name"] == "dispatch_quotation"), None)
    remediation = {
        "no_duplicate_effects": "Verify provider state after an ambiguous write and reuse the operation ID.",
        "approval_before_action": "Bind approval to the dispatched payload and check it before dispatch.",
        "tool_arguments_valid": "Validate arguments against the target tool schema before invocation.",
        "citations_valid": "Reference retrieved source IDs and verify quoted text against the source.",
        "recovery_succeeded": "Inspect the injected fault and verify recovery against provider state.",
    }
    return {
        "method": "deterministic", "trace_id": body["trace_id"], "failed_assertions": failed,
        "first_observed_violation": violation, "evidence": events[:20],
        "resulting_state": body["observation"]["state"],
        "remediation": next((remediation[a["type"]] for a in failed if a["type"] in remediation),
                            "Inspect the first failed assertion and its linked trace observations."),
        "confidence": "observed_violation" if violation else "insufficient_trace_evidence",
        "uncertainty": "The report cannot infer unobserved implementation causes.",
    }


def recent_results(store, owner, limit=12):
    for item in store.list_runs(owner, limit):
        if item["status"] in TERMINAL:
            yield store.get_run(owner, item["id"])


def search_failure_memory(store, owner, query=""):
    terms = query.casefold().split()
    hits = []
    for run in recent_results(store, owner):
        for execution in run["cases"]:
            body = execution.get("body")
            if not body or not body["trace_id"] or body["verdict"] not in {"FAIL", "ERROR"}:
                continue
            report = investigate(body)
            signature = sorted({a["type"] for a in report["failed_assertions"]})
            haystack = f"{body['case_name']} {body['agent_id']} {' '.join(signature)}".casefold()
            score = sum(term in haystack for term in terms)
            if not terms or score:
                hits.append({"trace_id": body["trace_id"], "case_name": body["case_name"], "signature": signature,
                             "agent_id": body["agent_id"], "agent_version": body["agent_version"],
                             "created": body["finished_at"], "score": score, "remediation": report["remediation"]})
    return sorted(hits, key=lambda hit: hit["score"], reverse=True)[:80]
