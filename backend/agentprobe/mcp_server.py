import os
from typing import Annotated, Any

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from .analytics import compare, investigate, search_failure_memory as search_memory, summarize
from .contracts import Name, QualityGate, RunRequest, Slug
from .dsl import compile_spec
from .store import Store

server = FastMCP("AgentProbe")
owner = "operator" if os.getenv("AGENTPROBE_API_TOKEN") else "local-mcp"
ShortId = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]


def database():
    return Store()


@server.tool()
def list_agents() -> list[dict[str, Any]]:
    """List built-in fixtures and registrations available to the MCP workspace."""
    return database().list_agents(owner)


@server.tool()
def list_datasets() -> list[dict[str, Any]]:
    """List dataset versions available to the MCP workspace."""
    return database().list_datasets(owner)


@server.tool()
def validate_evaluation_spec(text: Annotated[str, Field(max_length=96000)]) -> dict[str, Any]:
    """Compile a YAML or JSON assertion specification, with source lines."""
    return {"valid": True, "assertions": [vars(rule) for rule in compile_spec(text)]}


@server.tool()
def run_evaluation(agent_id: Slug, dataset_id: Slug, case_ids: list[Slug] | None = None) -> dict[str, Any]:
    """Queue a bounded synthetic evaluation when the operator has enabled MCP writes."""
    if os.getenv("AGENTPROBE_MCP_WRITE") != "1":
        raise ValueError("MCP evaluation execution is disabled by the operator.")
    db = database()
    if db.agent(owner, agent_id).kind != "fixture":
        raise ValueError("MCP execution is limited to synthetic fixtures.")
    return db.enqueue(owner, RunRequest(agent_id=agent_id, dataset_id=dataset_id,
                                        case_ids=case_ids or [], deadline_seconds=90, tool_budget=24))


@server.tool()
def get_evaluation_status(run_id: ShortId) -> dict[str, Any]:
    """Get persisted run progress and per-case verdicts."""
    return database().get_run(owner, run_id, detail=False)


@server.tool()
def get_evaluation_results(run_id: ShortId) -> dict[str, Any]:
    """Get aggregate metrics and execution identifiers without expanding every trace."""
    db = database()
    run = db.get_run(owner, run_id)
    return {**db.get_run(owner, run_id, detail=False), "metrics": summarize(run)}


@server.tool()
def get_execution_trace(trace_id: ShortId) -> dict[str, Any]:
    """Get the redacted observations and trace events for one execution."""
    return database().trace(owner, trace_id)


@server.tool()
def inspect_failed_case(trace_id: ShortId) -> dict[str, Any]:
    """Investigate one failure and return trace-backed evidence."""
    return investigate(database().trace(owner, trace_id))


@server.tool()
def compare_evaluation_runs(baseline_id: ShortId, candidate_id: ShortId) -> dict[str, Any]:
    """Compare two compatible terminal runs with the default quality gate."""
    db = database()
    return compare(db.get_run(owner, baseline_id), db.get_run(owner, candidate_id), QualityGate())


@server.tool()
def get_regression_report(comparison_id: ShortId) -> dict[str, Any]:
    """Read a stored comparison report by ID."""
    return database().comparison(owner, comparison_id)


@server.tool()
def search_failure_memory(query: Name) -> list[dict[str, Any]]:
    """Retrieve similar observed failures from recent persisted executions."""
    return search_memory(database(), owner, query)


if __name__ == "__main__":
    database().ready()
    server.run(transport="stdio")
