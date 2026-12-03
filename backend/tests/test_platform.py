import asyncio
import os
import subprocess
import sys
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from agentprobe.adapters import command_config, discover_tools, endpoint, execute_target, validate_agent
from agentprobe.contracts import Agent, Case, RunRequest
from agentprobe.main import create_app
from agentprobe.store import runs
from agentprobe.trace import Trace
from agentprobe.util import redact
from agentprobe.worker import work_once


def register(client, agent_id="test-fixture"):
    return client.post("/api/agents", json={"id": agent_id, "name": "Local evaluation fixture",
                      "version": "1.0", "kind": "fixture", "target": "reliable"})


def test_api_round_trip_and_scope(db, client):
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/ready").status_code == 200
    assert register(client).status_code == 201
    isolated = TestClient(create_app(db), client=("127.0.0.1", 45001))
    isolated.get("/api/session")
    assert isolated.get("/api/agents/test-fixture").status_code == 404
    source = '{"id":"sample","name":"Sample","input":{"quantity":3},"expected":{"task_completed":true}}'
    imported = client.post("/api/datasets/import", json={"id": "samples", "name": "Samples",
                                                        "format": "jsonl", "text": source})
    assert imported.status_code == 201, imported.text
    first = imported.json()["hash"]
    modified = client.put("/api/datasets/samples/cases/sample", json={
        "id": "sample", "name": "Changed", "input": {"quantity": 3},
        "expected": {"task_completed": True},
    })
    assert modified.status_code == 200
    assert modified.json()["hash"] != first
    assert client.get(f"/api/datasets/samples?version={first}").json()["cases"][0]["name"] == "Sample"
    queued = client.post("/api/evaluations/run", json={"agent_id": "test-fixture", "dataset_id": "samples",
                                                       "dataset_version": first})
    assert queued.status_code == 202, queued.text
    run_id = queued.json()["id"]
    assert asyncio.run(work_once(db))
    run = client.get(f"/api/evaluations/{run_id}").json()
    assert run["status"] == "COMPLETED"
    assert run["dataset_hash"] == first
    trace_id = run["cases"][0]["trace_id"]
    assert client.get(f"/api/traces/{trace_id}").json()["case_name"] == "Sample"
    assert isolated.get(f"/api/evaluations/{run_id}").status_code == 404
    assert isolated.get(f"/api/traces/{trace_id}").status_code == 404
    assert client.delete(f"/api/traces/{trace_id}").status_code == 204
    assert client.get(f"/api/traces/{trace_id}").status_code == 404


def test_unauthenticated_cross_origin_and_oversized_requests(db, client):
    unauthed = TestClient(create_app(db), client=("127.0.0.1", 45002))
    assert register(unauthed).status_code == 401
    assert client.post("/api/specs/validate", headers={"Origin": "https://untrusted.example"},
                       json={"text": "x"}).status_code == 403
    assert client.post("/api/specs/validate", json={"text": "x" * (512 * 1024)}).status_code == 413
    remote = TestClient(create_app(db), client=("192.0.2.1", 45002))
    assert remote.get("/api/agents").status_code == 403


def test_hosted_token_is_required(db, monkeypatch):
    monkeypatch.setenv("AGENTPROBE_HOSTED", "1")
    monkeypatch.setenv("AGENTPROBE_API_TOKEN", "a" * 36)
    with TestClient(create_app(db), client=("192.0.2.1", 45002)) as client:
        assert client.get("/api/agents").status_code == 401
        assert client.get("/api/agents", headers={"Authorization": "Bearer " + "a" * 36}).status_code == 200
        with pytest.raises(ValueError):
            endpoint("http://127.0.0.1:9000/")


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "http://localhost:9001", "http://169.254.169.254/latest",
    "https://10.0.0.3/api", "http://127.0.0.1:8010/../api",
    "http://127.0.0.1:8010/%2e%2e/api", "http://127.0.0.1:8010/api?key=value",
])
def test_endpoint_rejects_nonallowable_destinations(url):
    with pytest.raises(ValueError):
        endpoint(url)


def test_registration_requires_operator_configuration(monkeypatch):
    monkeypatch.delenv("AGENTPROBE_HTTP_ENDPOINTS", raising=False)
    with pytest.raises(ValueError):
        validate_agent(Agent(id="unapproved", name="Unapproved", version="1", kind="http", target="unknown"))
    monkeypatch.setenv("AGENTPROBE_MCP_COMMANDS", '{"fixture":{"command":"python","args":[],"tools":["sample"]}}')
    with pytest.raises(ValueError):
        command_config("fixture", "sample")


def test_redaction_avoids_provider_secret_persistence():
    assert redact({"api_key": "abc", "content": "Bearer xyz", "password_hash": "abcd", "text": "Quote"}) == {
        "api_key": "[REDACTED]", "content": "[REDACTED]", "password_hash": "[REDACTED]", "text": "Quote",
    }


def test_leases_resume_synthetic_and_fence_stale_results(db):
    config = RunRequest(agent_id="reliable", dataset_id="quotation-demo", case_ids=["healthy-quotation"])
    run_id = db.enqueue("scope", config)["id"]
    first_worker = db.claim(8)
    first_case = db.work_items(first_worker)[0]
    assert db.mark_running(first_worker, first_case)
    with db.engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.id == run_id).values(lease_until=0))
    assert asyncio.run(work_once(db))
    persisted = db.get_run("scope", run_id)
    assert persisted["status"] == "COMPLETED"
    assert persisted["cases"][0]["id"] == first_case["id"]
    assert not db.save(first_worker, persisted["cases"][0]["body"])


def test_case_recovers_after_worker_process_exits(db):
    config = RunRequest(agent_id="reliable", dataset_id="quotation-demo", case_ids=["healthy-quotation"])
    run_id = db.enqueue("scope", config)["id"]
    script = (
        "import os; from agentprobe.store import Store; db = Store(); "
        "job = db.claim(0.5); assert db.mark_running(job, db.work_items(job)[0]); os._exit(17)"
    )
    exit_result = subprocess.run([sys.executable, "-c", script], check=False, timeout=15,
                                 env={**os.environ, "AGENTPROBE_DATABASE_URL": str(db.engine.url)},
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert exit_result.returncode == 17
    assert db.get_run("scope", run_id)["cases"][0]["status"] == "RUNNING"
    deadline = time.monotonic() + 5
    while not asyncio.run(work_once(db)):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    assert db.get_run("scope", run_id)["status"] == "COMPLETED"


def test_interrupted_external_execution_is_not_repeated(db):
    db.add_agent("scope", Agent(id="external", name="External", version="1", kind="http", target="target"))
    config = RunRequest(agent_id="external", dataset_id="quotation-demo", case_ids=["healthy-quotation"])
    run_id = db.enqueue("scope", config)["id"]
    worker = db.claim(8)
    assert db.mark_running(worker, db.work_items(worker)[0])
    with db.engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.id == run_id).values(lease_until=0))

    async def unexpected(*_):
        pytest.fail("Interrupted external call must not be resubmitted.")

    assert asyncio.run(work_once(db, unexpected))
    assert db.get_run("scope", run_id)["status"] == "PARTIAL"


def test_worker_respects_cancellation_and_deadlines(db):
    config = RunRequest(agent_id="reliable", dataset_id="quotation-demo", case_ids=["healthy-quotation"])
    cancelled = db.enqueue("scope", config)["id"]
    db.cancel("scope", cancelled)
    assert asyncio.run(work_once(db))
    assert db.get_run("scope", cancelled)["status"] == "CANCELLED"
    expired = db.enqueue("scope", config)["id"]
    with db.engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.id == expired).values(deadline=0))
    assert asyncio.run(work_once(db))
    assert db.get_run("scope", expired)["status"] == "PARTIAL"


def test_trace_retention_preserves_coarse_run_metrics(db):
    config = RunRequest(agent_id="reliable", dataset_id="quotation-demo", case_ids=["healthy-quotation"])
    run_id = db.enqueue("scope", config)["id"]
    assert asyncio.run(work_once(db))
    before = db.get_run("scope", run_id)["cases"][0]["body"]
    assert db.expire_traces(1) == 0
    with db.engine.begin() as conn:
        conn.execute(update(runs).where(runs.c.id == run_id).values(finished="2000-01-01T00:00:00.000+00:00"))
    assert db.expire_traces(1) == 1
    after = db.get_run("scope", run_id)["cases"][0]["body"]
    assert not after["events"] and after["trace_id"] is None
    assert after["verdict"] == before["verdict"]
    assert after["observation"]["state"] == {"task": {"completed": True}}


def test_http_adapter_validates_maps_and_blocks_redirects(monkeypatch):
    real_client = httpx.AsyncClient
    observed = []

    def route(request):
        observed.append(request)
        if request.url.path == "/redirect":
            return httpx.Response(307, headers={"Location": "http://127.0.0.1:8020/unapproved"})
        assert request.content == b'{"question":"Quote"}'
        return httpx.Response(200, json={"answer": "OK"})

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(
        **kwargs, transport=httpx.MockTransport(route),
    ))
    monkeypatch.setenv("AGENTPROBE_HTTP_ENDPOINTS", '{"mock":{"url":"http://127.0.0.1:8020/agent"}}')
    agent = Agent(id="mapped", name="HTTP", version="1", kind="http", target="mock",
                  request_map={"question": "context.task"}, response_schema={"type": "object", "required": ["answer"]})
    case = Case(id="test", name="Test", input={"context": {"task": "Quote"}})
    output = asyncio.run(execute_target(agent, case, Trace(4), [], 42))
    assert output.output == {"answer": "OK"}
    monkeypatch.setenv("AGENTPROBE_HTTP_ENDPOINTS", '{"mock":{"url":"http://127.0.0.1:8020/redirect"}}')
    failure = asyncio.run(execute_target(agent, case, Trace(4), [], 42))
    assert failure.error == "http_307"
    assert len(observed) == 2


def test_mcp_stdio_tools(db, monkeypatch):
    import sys

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    env = {"AGENTPROBE_DATABASE_URL": str(db.engine.url), "AGENTPROBE_MCP_WRITE": "1"}
    for name in ("PYTHONPATH", "PYTHONHOME"):
        if os.getenv(name):
            env[name] = os.environ[name]
    params = StdioServerParameters(command=sys.executable, args=["-m", "agentprobe.mcp_server"], env=env)

    async def check():
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                names = {tool.name for tool in (await client.list_tools()).tools}
                assert {"list_agents", "run_evaluation", "get_execution_trace"} <= names
                assert not (await client.call_tool("list_agents", {})).isError
                result = await client.call_tool("run_evaluation", {
                    "agent_id": "reliable", "dataset_id": "quotation-demo", "case_ids": ["healthy-quotation"],
                })
                assert not result.isError, result.content
                await work_once(db)
                run_id = result.structuredContent["id"]
                status = await client.call_tool("get_evaluation_status", {"run_id": run_id})
                assert status.structuredContent["status"] == "COMPLETED"

    asyncio.run(check())


def test_authenticated_streamable_http_mcp_observes_and_validates(monkeypatch):
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("Test approved tool", json_response=True, stateless_http=True)

    @server.tool()
    def multiply(quantity: int) -> dict[str, int]:
        return {"total": quantity * 2}

    app = server.streamable_http_app()
    agent = Agent(id="mcp-http", name="MCP HTTP", version="1", kind="mcp", target="local",
                  mcp_transport="streamable_http", tool="multiply")
    monkeypatch.setenv("AGENTPROBE_MCP_HTTP_TOOLS", '{"local":["multiply"]}')
    monkeypatch.setenv("AGENTPROBE_HTTP_ENDPOINTS", '{"local":{"url":"http://127.0.0.1:8043/mcp",'
                       '"token_env":"AGENTPROBE_TARGET_MCP"}}')
    monkeypatch.setenv("AGENTPROBE_TARGET_MCP", "synthetic-test-token")
    real_client = httpx.AsyncClient

    async def authenticated(scope, receive, send):
        assert dict(scope["headers"])[b"authorization"] == b"Bearer synthetic-test-token"
        await app(scope, receive, send)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(
        **kwargs, transport=httpx.ASGITransport(app=authenticated),
    ))
    validate_agent(agent)

    async def check():
        async with app.router.lifespan_context(app):
            available = await discover_tools(agent)
            assert [t["name"] for t in available] == ["multiply"]
            valid = Case(id="test", name="Test", input={"quantity": 3})
            trace = Trace(2)
            result = await execute_target(agent, valid, trace, [], 42)
            assert result.output == {"total": 6}
            assert trace.events[1].kind == "tool_validation"
            invalid = valid.model_copy(update={"input": {"quantity": "3"}})
            result = await execute_target(agent, invalid, Trace(2), [], 42)
            assert result.error == "tool_arguments_invalid"

    asyncio.run(check())


def test_apply_yaml_to_dataset_creates_executable_snapshot(db, client):
    dataset = client.post("/api/datasets", json={"id": "yaml-suite", "name": "YAML suite", "cases": [{
        "id": "sample", "name": "Sample", "input": {"quantity": 4}, "expected": {"task_completed": True},
    }]}).json()
    response = client.post("/api/datasets/yaml-suite/cases/sample/spec", json={
        "text": "name: test\nversion: 1\nassertions:\n  - type: max_tool_calls\n    value: 1\n    severity: critical",
    })
    assert response.status_code == 200, response.text
    assert dataset["hash"] != response.json()["hash"]
    created = client.post("/api/evaluations/run", json={"agent_id": "reliable", "dataset_id": "yaml-suite"})
    assert asyncio.run(work_once(db))
    result = client.get("/api/evaluations/" + created.json()["id"]).json()["cases"][0]
    assert result["status"] == "FAIL"
    assert result["body"]["critical_failures"] == 1
