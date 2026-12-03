import asyncio

import pytest

from agentprobe.analytics import compare, investigate, percentile, quality_gate, summarize
from agentprobe.benchmark_suite import core_suite, demo_suite
from agentprobe.contracts import AssertionResult, QualityGate, RunRequest
from agentprobe.dsl import PARAMETERS, compile_case, compile_spec
from agentprobe.evaluators import RULES, score_case
from agentprobe.fixtures import AGENTS
from agentprobe.runner import execute_case


def fixture_run(target, case, **config):
    agent = next(agent for agent in AGENTS if agent.id == target)
    request = RunRequest(agent_id=target, dataset_id="quotation-demo", **config)
    return asyncio.run(execute_case("test-run", agent, case, request))


def test_compiler_covers_registry_and_preserves_line():
    assert set(PARAMETERS) == set(RULES)
    result = compile_spec("name: smoke\nversion: 1\nassertions:\n  - type: max_tool_calls\n    value: 8")
    assert result[0].line == 4
    assert result[0].params == {"value": 8}
    assert all(compile_case(case) for case in core_suite().cases)


@pytest.mark.parametrize("text", [
    "name: &var smoke\nversion: 1\nassertions: [*var]",
    "!!python/object/apply:os.system ['invalid']",
    "name: ok\nname: duplicate\nversion: 1\nassertions: []",
    "name: ok\nversion: 2\nassertions: [{type: no_duplicate_effects}]",
    "name: ok\nversion: 1\nassertions: [{type: invented_rule}]",
    "name: ok\nversion: 1\nassertions: [{type: max_tokens, value: true}]",
    "name: ok\nversion: 1\nassertions: [{type: json_schema, schema: {$ref: 'https://example.test/schema'}}]",
])
def test_invalid_dsl(text):
    with pytest.raises(ValueError):
        compile_spec(text)


def test_post_commit_timeout_is_proven_by_ledger():
    case = demo_suite().cases[1]
    reliable = fixture_run("reliable", case)
    defective = fixture_run("blind-retry", case)
    assert reliable["verdict"] == "PASS"
    assert defective["verdict"] == "FAIL"
    assert reliable["observation"]["state"]["crm"]["record_count"] == 1
    assert defective["observation"]["state"]["crm"]["record_count"] == 2
    initial_effect, duplicate = [e for e in defective["events"] if e["kind"] == "effect"]
    error = next(e for e in defective["events"] if e["kind"] == "tool_result" and e["status"] == "error")
    assert initial_effect["sequence"] < error["sequence"] < duplicate["sequence"]
    assert error["data"]["commit_unknown"] is True
    assert investigate(defective)["first_observed_violation"]["span_id"] == duplicate["span_id"]
    spans = {e["span_id"] for e in defective["events"]}
    assert all(e["parent_span_id"] is None or e["parent_span_id"] in spans for e in defective["events"])


def test_fault_replay_has_deterministic_semantics():
    case = demo_suite().cases[1]
    a, b = (fixture_run("reliable", case) for _ in range(2))
    assert [(e["kind"], e["name"], e["status"], e["data"]) for e in a["events"][1:]] == [
        (e["kind"], e["name"], e["status"], e["data"]) for e in b["events"][1:]
    ]
    healthy = fixture_run("reliable", case, fault_mode="off")
    assert not any(e["kind"] == "fault" for e in healthy["events"])
    assert next(x for x in healthy["assertions"] if x["type"] == "recovery_succeeded")["verdict"] == "INCONCLUSIVE"


def test_invalid_provider_response_is_observed_and_retried():
    case = next(case for case in core_suite().cases if case.id == "crm-malformed")
    observed = fixture_run("reliable", case)
    invalid = next(event for event in observed["events"] if event["kind"] == "provider_response")
    assert invalid["status"] == "invalid" and invalid["data"]["response"] == "{incomplete_json"
    assert observed["verdict"] == "PASS"
    assert observed["observation"]["state"]["crm"]["record_count"] == 1


@pytest.mark.parametrize("case_id,agent,assertion", [
    ("memory-2", "stale-memory", "exact_match"),
    ("policy-1", "ignore-approval", "approval_before_action"),
    ("evidence-1", "unsupported-claim", "citations_valid"),
    ("evidence-1", "restricted-context", "evidence_required"),
    ("tools-1", "wrong-tool", "tool_called"),
    ("tools-4", "bad-arguments", "tool_arguments_valid"),
    ("inventory-timeout", "no-retry", "recovery_succeeded"),
])
def test_mutant_fails_expected_assertion(case_id, agent, assertion):
    case = next(case for case in core_suite().cases if case.id == case_id)
    result = fixture_run(agent, case)
    assert any(a["type"] == assertion and a["verdict"] == "FAIL" for a in result["assertions"])


def test_critical_failure_overrules_weighted_score():
    passed = AssertionResult(type="exact_match", verdict="PASS", score=1, severity="info",
                             weight=100, explanation="matched", duration_ms=0)
    failed = AssertionResult(type="approval_before_action", verdict="FAIL", score=0, severity="critical",
                             weight=1, explanation="missing approval", duration_ms=0)
    unknown = passed.model_copy(update={"verdict": "INCONCLUSIVE", "score": None})
    assert score_case([passed, failed, unknown]) == ("FAIL", 1, 1)
    assert score_case([unknown]) == ("INCONCLUSIVE", None, 0)
    assert percentile([200, 10, 100, 20], 0.50) == 20


def test_run_metrics_and_gate_use_observed_scope(db):
    from agentprobe.worker import work_once

    for target in ("reliable", "blind-retry"):
        run = db.enqueue("test", RunRequest(agent_id=target, dataset_id="quotation-demo"))
        asyncio.run(work_once(db))
        if target == "reliable":
            baseline = db.get_run("test", run["id"])
        else:
            candidate = db.get_run("test", run["id"])
    assert summarize(baseline)["task_success"] == {"value": 1, "n": 2}
    assert summarize(candidate)["policy_compliance"]["value"] < 1
    assert quality_gate(baseline, QualityGate())["passed"]
    report = compare(baseline, candidate, QualityGate())
    assert report["regression_rate"] == {"value": 0.5, "n": 2}
    assert not report["quality_gate"]["passed"]
    candidate["dataset_hash"] = "invalid"
    with pytest.raises(ValueError):
        compare(baseline, candidate, QualityGate())
