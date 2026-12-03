import asyncio
import ipaddress
import json
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Protocol
from urllib.parse import urlsplit

import httpx
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from .contracts import Agent, Case, Fault, Observation
from .fixtures import VARIANTS, execute_fixture
from .trace import Trace
from .util import check_schema, path_value

MAX_RESPONSE = 512 * 1024


class Executor(Protocol):
    async def __call__(self, agent: Agent, case: Case, trace: Trace,
                       faults: list[Fault], seed: int) -> Observation: ...


def settings(name):
    result = json.loads(os.getenv(f"AGENTPROBE_{name}", "{}"))
    if not isinstance(result, dict):
        raise ValueError(f"AGENTPROBE_{name} must be a JSON object.")
    return result


def endpoint(value, *, loopback_only=False):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9:/._\[\]-]+", value):
        raise ValueError("Endpoint must be a literal URL without query, fragment or credentials.")
    url = urlsplit(value)
    try:
        address = ipaddress.ip_address(url.hostname or "")
        port = url.port
    except ValueError as exc:
        raise ValueError("Endpoint must use a literal IP and valid port.") from exc
    local = address.is_loopback
    if address.is_multicast or (not local and not address.is_global):
        raise ValueError("Only loopback and global unicast destinations are supported.")
    if (loopback_only and not local) or (local and os.getenv("AGENTPROBE_HOSTED") == "1"):
        raise ValueError("Destination is unavailable in this mode.")
    if not (url.scheme == "https" or local and url.scheme == "http") or port == 0:
        raise ValueError("Use HTTPS for external destinations and HTTP(S) for approved loopback.")
    if any(part in {".", ".."} for part in url.path.split("/")):
        raise ValueError("Endpoint path contains a relative segment.")
    return value


def endpoint_config(agent):
    config = settings("HTTP_ENDPOINTS").get(agent.target)
    if not isinstance(config, dict) or set(config) - {"url", "token_env"}:
        raise ValueError("Target has no valid operator endpoint configuration.")
    url = endpoint(config.get("url"), loopback_only=agent.kind in {"saga", "context"})
    token_env = config.get("token_env")
    if token_env and (not isinstance(token_env, str) or not re.fullmatch(r"AGENTPROBE_TARGET_[A-Z0-9_]+", token_env)):
        raise ValueError("Target credential references must use AGENTPROBE_TARGET_* variables.")
    token = os.environ.get(token_env) if token_env else None
    if token_env and not token:
        raise ValueError("Operator target credential is missing.")
    return url, {"Authorization": f"Bearer {token}"} if token else {}


def command_config(target, tool=None):
    if os.getenv("AGENTPROBE_HOSTED") == "1":
        raise ValueError("stdio targets are unavailable in hosted mode.")
    value = settings("MCP_COMMANDS").get(target)
    if not isinstance(value, dict) or set(value) != {"command", "args", "tools"}:
        raise ValueError("Target has no operator-approved stdio command.")
    command, args, tools = value["command"], value["args"], value["tools"]
    if (not isinstance(command, str) or not Path(command).is_absolute() or not Path(command).is_file()
            or not isinstance(args, list) or not all(isinstance(arg, str) for arg in args)
            or not isinstance(tools, list) or not tools or not all(isinstance(item, str) for item in tools)
            or tool is not None and tool not in tools):
        raise ValueError("Invalid or unauthorized stdio command or tool.")
    return StdioServerParameters(command=command, args=args), tools


def mcp_http_config(agent):
    url, headers = endpoint_config(agent)
    tools = settings("MCP_HTTP_TOOLS").get(agent.target)
    if not headers or not isinstance(tools, list) or agent.tool not in tools:
        raise ValueError("Streamable HTTP requires operator-managed authentication and an approved tool.")
    return url, headers, tools


def validate_agent(agent: Agent):
    for schema in (agent.request_schema, agent.response_schema):
        if schema is not None:
            check_schema(schema)
    if agent.kind == "fixture" and agent.target not in VARIANTS:
        raise ValueError("Unknown fixture.")
    if agent.kind in {"http", "saga", "context"}:
        endpoint_config(agent)
    if agent.kind == "mcp":
        if not agent.tool:
            raise ValueError("An approved tool must be selected.")
        if agent.mcp_transport == "streamable_http":
            mcp_http_config(agent)
        else:
            command_config(agent.target, agent.tool)
    elif agent.mcp_transport != "stdio":
        raise ValueError("MCP transport settings require an MCP target.")
    if agent.kind in {"saga", "context"} and (agent.request_map or agent.request_schema or agent.response_schema):
        raise ValueError("The project adapter defines its own contract.")
    if agent.kind != "http" and agent.response_format != "json":
        raise ValueError("Observation envelopes are supported by the HTTP adapter.")


@asynccontextmanager
async def mcp_connection(agent):
    if agent.mcp_transport == "streamable_http":
        url, headers, allowed = mcp_http_config(agent)
        async with httpx.AsyncClient(headers=headers, follow_redirects=False, trust_env=False,
                                     timeout=httpx.Timeout(agent.timeout_seconds, connect=4)) as client:
            async with streamable_http_client(url, http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    yield session, allowed
        return
    params, allowed = command_config(agent.target, agent.tool)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session, allowed


async def discover_tools(agent):
    async with asyncio.timeout(agent.timeout_seconds):
        async with mcp_connection(agent) as (session, allowed):
            result = await session.list_tools()
            return [{"name": t.name, "description": t.description, "schema": t.inputSchema}
                    for t in result.tools if t.name in allowed]


class TargetError(Exception):
    pass


def schema_ok(schema, payload):
    return schema is None or Draft202012Validator(schema).is_valid(payload)


def map_input(agent, case):
    missing = object()
    if not agent.request_map:
        return case.input
    payload = {destination: path_value(case.input, source, missing)
               for destination, source in agent.request_map.items()}
    return {key: value for key, value in payload.items() if value is not missing}


async def request(client, method, url, trace, name, body=None, *, expected_status=(), **kwargs):
    span = trace.start_tool(name, body if body is not None else {"method": method})
    try:
        async with client.stream(method, url, json=body, **kwargs) as response:
            expected_error = response.status_code in expected_status
            if not expected_error:
                response.raise_for_status()
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > MAX_RESPONSE:
                    raise TargetError("response_limit_exceeded")
            value = json.loads(data, parse_constant=lambda _: None)
            trace.add("tool_result", name, "rejected" if expected_error else "ok", parent=span,
                      http_status=response.status_code)
            return value
    except (httpx.HTTPError, ValueError, TargetError) as exc:
        code = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        trace.add("tool_result", name, "error", parent=span, http_status=code, error=type(exc).__name__)
        raise TargetError(f"http_{code}" if code is not None else type(exc).__name__) from exc


async def http_agent(client, url, agent, case, trace):
    payload = map_input(agent, case)
    if not schema_ok(agent.request_schema, payload):
        return Observation(error="request_schema_invalid")
    output = await request(client, "POST", url, trace, "http_agent", payload)
    if not schema_ok(agent.response_schema, output):
        return Observation(error="response_schema_invalid", output=output, capabilities={"output", "tools"})
    if agent.response_format == "observation-v1":
        if not isinstance(output, dict) or "capabilities" in output:
            return Observation(error="invalid_observation_envelope")
        try:
            observed = Observation.model_validate(output)
        except ValidationError:
            return Observation(error="invalid_observation_envelope")
        supported = {"tools"}
        supported.update(key for key in ("output", "state", "evidence") if key in output)
        if observed.tokens is not None and observed.token_source:
            supported.add("tokens")
        elif observed.tokens is not None:
            return Observation(error="missing_token_provenance")
        trace.add("observation", "http_observation_envelope", source="target_reported",
                  capabilities=sorted(supported))
        observed.capabilities = supported
        return observed
    return Observation(output=output, capabilities={"output", "tools"})


async def mcp_agent(agent, case, trace):
    args = map_input(agent, case)
    async with mcp_connection(agent) as (session, _):
        tools = await session.list_tools()
        tool = next((item for item in tools.tools if item.name == agent.tool), None)
        if tool is None:
            return Observation(error="approved_tool_not_discovered")
        check_schema(tool.inputSchema)
        span = trace.start_tool(tool.name, args)
        valid = schema_ok(tool.inputSchema, args) and schema_ok(agent.request_schema, args)
        trace.add("tool_validation", tool.name, "ok" if valid else "error", parent=span)
        capabilities = {"tools", "arguments"}
        if not valid:
            return Observation(error="tool_arguments_invalid", capabilities=capabilities)
        result = await session.call_tool(tool.name, args)
        raw = result.model_dump_json()
        if len(raw.encode("utf-8")) > MAX_RESPONSE:
            return Observation(error="response_limit_exceeded", capabilities=capabilities)
        trace.add("tool_result", tool.name, "error" if result.isError else "ok", parent=span)
        output = result.structuredContent if result.structuredContent is not None else json.loads(raw)["content"]
        error = ("mcp_tool_error" if result.isError else
                 "response_schema_invalid" if not schema_ok(agent.response_schema, output) else None)
        return Observation(output=output, capabilities=capabilities | {"output"}, error=error)


async def saga_agent(client, base, case, trace):
    mode = case.input.get("scenario", "baseline")
    if mode not in {"baseline", "crm-lost-response", "invalid-inventory"}:
        raise TargetError("unsupported_saga_scenario")
    if mode == "crm-lost-response":
        result = await request(client, "POST", f"{base}/api/chaos/scenarios/rfq_01", trace,
                               "saga.trigger", {"chaos_config": {"drop_response_after_write_on_step": 2}})
    else:
        result = await request(client, "POST", f"{base}/api/runs", trace, "saga.create", {
            "customer_name": "AgentProbe synthetic client", "customer_email": "agentprobe@example.test",
            "raw_request": "5 x APL-001" if mode == "baseline" else "999999 x APL-001",
        }, expected_status=(422,) if mode == "invalid-inventory" else ())
    if mode == "invalid-inventory" and isinstance(result.get("error"), dict):
        trace.add("state", "REJECTED", target_code=result["error"].get("code"))
        return Observation(output=result, capabilities={"output", "tools", "state"},
                           state={"task": {"completed": False, "status": "REJECTED"}})
    run_id = result["run"]["id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", run_id):
        raise TargetError("invalid_saga_run_id")
    if mode == "crm-lost-response":
        trace.add("external_fault", "saga.crm_lost_response", "configured",
                  run_id=run_id, response_status=result["run"]["status"])
        result = await request(client, "POST", f"{base}/api/runs/{run_id}/resume", trace, "saga.resume", {})
    result = await request(client, "GET", f"{base}/api/runs/{run_id}/trace", trace, "saga.trace")
    state = result["run"]["status"]
    trace.add("state", state, target_run_id=run_id)
    return Observation(output=result, capabilities={"output", "tools", "state"}, state={
        "task": {"completed": state in {"COMPLETED", "AWAITING_APPROVAL"}, "status": state},
        "crm": {"record_count": len(result["external_records"]["quotes"])},
    })


async def context_agent(client, base, case, trace):
    query = case.input.get("query")
    document = case.input.get("document")
    budget = case.input.get("token_budget", 600)
    if (not isinstance(query, str) or not 2 <= len(query) <= 3000
            or not isinstance(document, str) or not 1 <= len(document.encode()) <= 95000
            or type(budget) is not int or not 32 <= budget <= 32000):
        raise TargetError("invalid_context_case")
    uploaded = await request(client, "POST", f"{base}/api/documents/upload", trace, "context.upload",
                             files={"files": ("agentprobe-evidence.md", document.encode(), "text/markdown")})
    identifier = uploaded["documents"][0]["id"]
    if not re.fullmatch(r"doc_[0-9a-f]{24}", identifier):
        raise TargetError("invalid_context_document_id")
    config = {
        "document_ids": [identifier], "query": query, "token_budget": budget,
        "retrieval_mode": "coverage", "semantic": False,
    }
    result = await request(client, "POST", f"{base}/api/context/compile", trace, "context.compile", config)
    if case.input.get("compare_strategies") is True:
        naive = await request(client, "POST", f"{base}/api/context/compile", trace, "context.compile_naive",
                              {**config, "retrieval_mode": "naive"})
        phrases = case.input.get("evidence_phrases", [])
        if (not isinstance(phrases, list) or len(phrases) > 20
                or not all(isinstance(phrase, str) and 0 < len(phrase) <= 160 for phrase in phrases)):
            raise TargetError("invalid_evidence_phrases")
        result["agentprobe_comparison"] = {
            "full": {"tokens": result["metrics"]["original_tokens"], "evidence": [p for p in phrases if p in document]},
            "coverage": {"tokens": result["metrics"]["compiled_tokens"], "evidence": [p for p in phrases if p in result["markdown"]],
                         "latency_ms": result["metrics"]["latency_ms"]},
            "naive": {"tokens": naive["metrics"]["compiled_tokens"], "evidence": [p for p in phrases if p in naive["markdown"]],
                      "latency_ms": naive["metrics"]["latency_ms"]},
        }
    if case.input.get("recover_omitted") is True and result["manifest"]:
        chunk_id = result["manifest"][0]["chunk_id"]
        if not re.fullmatch(r"ch_[0-9a-f]{24}", chunk_id):
            raise TargetError("invalid_context_chunk_id")
        result["agentprobe_expansion"] = await request(
            client, "POST", f"{base}/api/context/expand", trace, "context.expand", {"chunk_id": chunk_id},
        )
    return Observation(output=result, capabilities={"output", "tools"})


async def execute_target(agent: Agent, case: Case, trace: Trace, faults: list[Fault], seed: int):
    if agent.kind == "fixture":
        return await execute_fixture(agent, case, trace, faults, seed)
    if faults:
        return Observation(error="external_fault_injection_disallowed")
    try:
        if agent.kind == "mcp":
            return await mcp_agent(agent, case, trace)
        url, headers = endpoint_config(agent)
        async with httpx.AsyncClient(headers=headers, follow_redirects=False, trust_env=False,
                                     timeout=httpx.Timeout(agent.timeout_seconds, connect=4)) as client:
            if agent.kind == "saga":
                return await saga_agent(client, url.rstrip("/"), case, trace)
            if agent.kind == "context":
                return await context_agent(client, url.rstrip("/"), case, trace)
            return await http_agent(client, url, agent, case, trace)
    except TargetError as exc:
        return Observation(error=str(exc))
