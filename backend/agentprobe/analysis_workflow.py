import asyncio
import json
from functools import lru_cache
from typing import Literal, NotRequired, TypedDict

from pydantic import Field

from .analytics import investigate
from .contracts import Contract
from .judge import complete_typed
from .util import redact


class Plan(Contract):
    assertion_types: list[str] = Field(max_length=12)
    focus: str = Field(max_length=350)


class Selection(Contract):
    span_ids: list[str] = Field(max_length=12)


class Diagnosis(Contract):
    span_ids: list[str] = Field(max_length=12)
    divergence_span: str | None
    remediation: str = Field(max_length=700)
    certainty: Literal["observed", "uncertain"]


class Verification(Contract):
    status: Literal["verified", "request_more_evidence", "insufficient_evidence"]
    reason: str = Field(max_length=400)


class AnalysisState(TypedDict):
    trace: dict
    mode: str
    reference: dict
    plan: NotRequired[Plan]
    selection: NotRequired[Selection]
    diagnosis: NotRequired[Diagnosis]
    verification: NotRequired[Verification]
    passes: NotRequired[int]
    model: NotRequired[str]


async def plan_analysis(state: AnalysisState):
    failed = state["reference"]["failed_assertions"]
    available = list(dict.fromkeys(item["type"] for item in failed))[:12]
    result = Plan(assertion_types=available, focus="Investigate recorded failed and errored assertions.")
    if state["mode"] == "model" and available:
        model, candidate = await complete_typed(
            "Evaluation planner: select relevant assertion types only from the supplied failures.",
            {"case": state["trace"]["case_name"], "failed_assertion_types": available}, Plan, 350,
        )
        chosen = list(dict.fromkeys(item for item in candidate.assertion_types if item in available))
        result = Plan(assertion_types=chosen or available, focus=candidate.focus)
        return {"plan": result, "model": model}
    return {"plan": result}


def evidence_pool(state: AnalysisState):
    events = {event["span_id"]: event for event in state["trace"]["events"]}
    related = [
        span_id for assertion in state["reference"]["failed_assertions"]
        if assertion["type"] in state["plan"].assertion_types for span_id in assertion["span_ids"]
        if span_id in events
    ]
    observed = state["reference"]["first_observed_violation"]
    if observed:
        related.insert(0, observed["span_id"])
    if state.get("passes", 0) > 0 or not related:
        related.extend(event["span_id"] for event in events.values()
                       if event["status"] in {"error", "injected", "unverified"})
    return [events[span_id] for span_id in list(dict.fromkeys(related))[:20]]


async def collect_evidence(state: AnalysisState):
    observations = evidence_pool(state)
    allowed = [event["span_id"] for event in observations]
    ids = allowed[:12]
    if state["mode"] == "model" and allowed:
        _, candidate = await complete_typed(
            "Evidence analyst: select relevant existing span IDs. Return an empty list if evidence is insufficient.",
            {"focus": state["plan"].focus,
             "events": [{key: item[key] for key in ("span_id", "kind", "name", "status")} for item in observations]},
            Selection, 350,
        )
        ids = [span_id for span_id in dict.fromkeys(candidate.span_ids) if span_id in allowed]
    return {"selection": Selection(span_ids=ids), "passes": state.get("passes", 0) + 1}


async def analyze_failure(state: AnalysisState):
    reference = state["reference"]
    divergence = reference["first_observed_violation"]
    selected = state["selection"].span_ids
    if state["mode"] == "model" and selected:
        events = [event for event in evidence_pool(state) if event["span_id"] in selected]
        snapshots = [{**event, "data": json_value(event["data"])} for event in events]
        _, candidate = await complete_typed(
            "Root-cause analyst: identify the earliest evidenced divergence and propose one remediation. "
            "Use uncertain if the evidence does not support a diagnosis. Cite only supplied span IDs.",
            {"types": state["plan"].assertion_types, "events": snapshots}, Diagnosis, 550,
        )
        return {"diagnosis": candidate}
    return {"diagnosis": Diagnosis(
        span_ids=selected, divergence_span=divergence["span_id"] if divergence else None,
        remediation=reference["remediation"], certainty="observed" if divergence else "uncertain",
    )}


def json_value(data):
    content = json.dumps(data, ensure_ascii=True)
    return data if len(content) <= 500 else {"excerpt": content[:500], "truncated": True}


async def verify_analysis(state: AnalysisState):
    draft = state["diagnosis"]
    selected = set(state["selection"].span_ids)
    cited = set(draft.span_ids)
    valid = (
        draft.certainty == "observed" and draft.divergence_span in selected
        and draft.divergence_span in cited and cited <= selected
    )
    if valid and state["mode"] == "model":
        evidence = [event for event in evidence_pool(state) if event["span_id"] in cited]
        _, verdict = await complete_typed(
            "Verification agent: check the proposed trace divergence and remediation against the supplied observations. "
            "Request more evidence if the diagnosis overstates what the trace shows.",
            {"diagnosis": draft.model_dump(),
             "evidence": [{**event, "data": json_value(event["data"])} for event in evidence]},
            Verification, 400,
        )
        valid = verdict.status == "verified"
    if valid:
        verification = Verification(status="verified", reason="The selected spans support the reported divergence.")
    elif state.get("passes", 0) < 2:
        verification = Verification(status="request_more_evidence", reason="Expand the recorded evidence selection.")
    else:
        verification = Verification(status="insufficient_evidence", reason="The selected observations did not establish the diagnosis.")
    return {"verification": verification}


def transition(state: AnalysisState):
    return "collect" if state["verification"].status == "request_more_evidence" else "end"


@lru_cache(maxsize=1)
def graph():
    try:
        from langgraph.graph import END, START, StateGraph
    except ImportError as exc:
        raise ValueError("Install the AgentProbe analysis extra to enable the LangGraph workflow.") from exc

    builder = StateGraph(AnalysisState)
    builder.add_node("plan", plan_analysis)
    builder.add_node("collect", collect_evidence)
    builder.add_node("analyze", analyze_failure)
    builder.add_node("verify", verify_analysis)
    builder.add_edge(START, "plan")
    builder.add_edge("plan", "collect")
    builder.add_edge("collect", "analyze")
    builder.add_edge("analyze", "verify")
    builder.add_conditional_edges("verify", transition, {"collect": "collect", "end": END})
    return builder.compile()


async def run_analysis(trace, mode="rules"):
    reference = investigate(trace)
    if mode == "rules":
        return reference
    if mode not in {"graph", "model"}:
        raise ValueError("Analysis mode must be rules, graph or model.")
    workflow = graph()
    from langsmith import tracing_context

    with tracing_context(enabled=False):
        async with asyncio.timeout(45):
            state = await workflow.ainvoke(
                {"trace": trace, "mode": mode, "reference": reference}, config={"recursion_limit": 10},
            )
    verification = state["verification"]
    report = {
        **reference,
        "method": "langgraph_model_roles" if mode == "model" else "langgraph_deterministic",
        "model": state.get("model"), "evidence_passes": state["passes"],
        "plan": state["plan"].model_dump(),
        "verification": verification.model_dump(),
    }
    if verification.status == "verified":
        draft = state["diagnosis"]
        selected = [event for event in trace["events"] if event["span_id"] in draft.span_ids]
        report["advisory_diagnosis"] = draft.model_dump()
        report["supporting_observations"] = selected
    return redact(report)
