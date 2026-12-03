import asyncio
import json
import time

import httpx
import pytest

from agentprobe.judge import Judgment, assess, calibration
from agentprobe.telemetry import export_case


def test_model_judge_is_advisory_and_rejects_unlinked_evidence(monkeypatch):
    monkeypatch.setenv("AGENTPROBE_JUDGE_URL", "http://127.0.0.1:8040/v1/chat/completions")
    monkeypatch.setenv("AGENTPROBE_JUDGE_MODEL", "test-model")
    monkeypatch.setenv("AGENTPROBE_JUDGE_API_KEY", "synthetic-test-value")
    judgment = {"verdict": "pass", "score": 0.8, "confidence": 0.6, "evidence": ["span1"],
                "explanation": "Synthetic judge returned pass."}
    body = {"case_name": "Post-commit retry", "verdict": "FAIL", "critical_failures": 1, "trace_id": "trace1",
            "events": [{"span_id": "span1", "kind": "effect", "name": "CRM", "status": "committed",
                        "data": {"authorization": "Bearer synthetic-example"}}], "observation": {}}
    model_client = httpx.AsyncClient

    def response(request):
        assert request.headers["authorization"] == "Bearer synthetic-test-value"
        assert b"synthetic-example" not in request.content
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(judgment)}}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: model_client(
        **kwargs, transport=httpx.MockTransport(response),
    ))
    result = asyncio.run(assess(body, "Check recovery."))
    assert result["disagreement"] and result["critical_failures"] == 1
    assert body["verdict"] == "FAIL"
    assert calibration([(Judgment.model_validate(judgment), "fail")])["agreement_rate"] == 0
    judgment["evidence"] = ["unobserved"]
    with pytest.raises(ValueError, match="absent from the source"):
        asyncio.run(assess(body, "Check recovery."))


def test_optional_otel_span_excludes_observation(monkeypatch):
    pytest.importorskip("opentelemetry.sdk.trace")
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    provider = TracerProvider()
    memory = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(memory))
    monkeypatch.setattr("agentprobe.telemetry.exporter", lambda: provider.get_tracer("test"))
    stamp = time.time_ns()
    export_case({"run_id": "run", "case_id": "case", "trace_id": "trace", "verdict": "PASS",
                 "latency_ms": 1.0, "critical_failures": 0, "observation": {"secret": "hidden"}}, stamp, stamp + 10)
    span, = memory.get_finished_spans()
    assert span.name == "evaluation.case"
    assert span.attributes["agentprobe.trace_id"] == "trace"
    assert "hidden" not in str(span.attributes)
    assert span.start_time == stamp
    provider.shutdown()


def test_langgraph_roles_use_only_trace_backed_evidence(monkeypatch):
    pytest.importorskip("langgraph.graph")
    from agentprobe.analysis_workflow import run_analysis
    from agentprobe.benchmark_suite import demo_suite
    from agentprobe.contracts import RunRequest
    from agentprobe.fixtures import AGENTS
    from agentprobe.runner import execute_case

    agent = next(item for item in AGENTS if item.id == "blind-retry")
    trace = asyncio.run(execute_case("graph-test", agent, demo_suite().cases[1], RunRequest(
        agent_id=agent.id, dataset_id="quotation-demo",
    )))
    reference = asyncio.run(run_analysis(trace, "graph"))
    assert reference["verification"]["status"] == "verified"
    span_id = reference["first_observed_violation"]["span_id"]
    assert reference["advisory_diagnosis"]["divergence_span"] == span_id

    monkeypatch.setenv("AGENTPROBE_JUDGE_URL", "http://127.0.0.1:8040/v1/chat/completions")
    monkeypatch.setenv("AGENTPROBE_JUDGE_MODEL", "test-model")
    monkeypatch.setenv("AGENTPROBE_JUDGE_API_KEY", "synthetic-test-value")
    model_client = httpx.AsyncClient
    responses = iter([
        {"assertion_types": ["no_duplicate_effects"], "focus": "Inspect provider effects."},
        {"span_ids": [span_id]},
        {"span_ids": [span_id], "divergence_span": span_id, "certainty": "observed",
         "remediation": "Verify the original operation before retrying."},
        {"status": "verified", "reason": "The duplicate write is recorded."},
    ])

    def responder(request):
        payload = json.loads(request.content)
        assert payload["max_completion_tokens"] <= 550
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(next(responses))}}]})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: model_client(
        **kwargs, transport=httpx.MockTransport(responder),
    ))
    result = asyncio.run(run_analysis(trace, "model"))
    assert result["method"] == "langgraph_model_roles"
    assert result["verification"]["status"] == "verified"
    assert result["evidence_passes"] == 1
    assert trace["verdict"] == "FAIL"
    with pytest.raises(StopIteration):
        next(responses)


def test_langgraph_bounded_evidence_retry():
    pytest.importorskip("langgraph.graph")
    from agentprobe.analysis_workflow import run_analysis

    trace = {"case_name": "Insufficient evidence", "trace_id": "gap", "events": [],
             "observation": {"state": {}}, "assertions": [
                 {"type": "tool_arguments_valid", "verdict": "FAIL", "span_ids": []},
             ]}
    result = asyncio.run(run_analysis(trace, "graph"))
    assert result["verification"]["status"] == "insufficient_evidence"
    assert result["evidence_passes"] == 2
    assert "advisory_diagnosis" not in result
