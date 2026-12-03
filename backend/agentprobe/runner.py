import asyncio
import logging
from uuid import NAMESPACE_URL, uuid5

from .contracts import Agent, Case, Observation, RunRequest
from .dsl import EVALUATOR_VERSION, compile_case
from .evaluators import Context, evaluate, score_case
from .fixtures import execute_fixture
from .trace import Trace
from .util import redact, utc

logger = logging.getLogger(__name__)


def execution_id(run_id: str, case_id: str, trial: int):
    return uuid5(NAMESPACE_URL, f"agentprobe/{run_id}/{case_id}/{trial}").hex


async def execute_case(run_id: str, agent: Agent, case: Case, config: RunRequest, trial=1,
                       executor=None):
    trace = Trace(config.tool_budget)
    faults = {"dataset": case.faults, "override": config.faults, "off": []}[config.fault_mode]
    selected = executor or execute_fixture
    started = utc()
    try:
        async with asyncio.timeout(min(config.case_timeout_seconds, agent.timeout_seconds)):
            obs = await selected(agent, case, trace, faults, config.seed + trial - 1)
    except TimeoutError:
        obs = Observation(error="case_deadline_exceeded")
    except Exception as exc:
        logger.warning("Target execution failed (%s)", type(exc).__name__)
        obs = Observation(error=f"target_execution_failed:{type(exc).__name__}")
    if obs.error:
        trace.add("error", obs.error, "error")
    trace.finish("error" if obs.error else "ok")
    latency = trace.elapsed_ms
    evaluation = evaluate(compile_case(case), Context(case, obs, trace.events, latency))
    verdict, score, critical = score_case(evaluation, obs.error)
    observation = obs.model_dump(mode="json")
    observation["capabilities"] = sorted(obs.capabilities)
    return redact({
        "id": execution_id(run_id, case.id, trial), "run_id": run_id, "case_id": case.id,
        "case_name": case.name, "category": case.category, "trial": trial,
        "trace_id": trace.id, "agent_id": agent.id, "agent_version": agent.version,
        "model": agent.model, "model_settings": agent.model_settings,
        "verdict": verdict, "score": score, "critical_failures": critical,
        "latency_ms": latency, "started_at": started, "finished_at": utc(),
        "observation": observation, "events": [e.model_dump() for e in trace.events],
        "assertions": [result.model_dump() for result in evaluation], "evaluator_version": EVALUATOR_VERSION,
    })
