import argparse
import asyncio
import json
import os
import secrets
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx

from agentprobe.adapters import execute_target
from agentprobe.contracts import Agent, Case, RunRequest
from agentprobe.runner import execute_case
from agentprobe.util import utc


def wait(url):
    deadline = monotonic() + 20
    while monotonic() < deadline:
        try:
            if httpx.get(url, timeout=1, trust_env=False).is_success:
                return
        except httpx.HTTPError:
            pass
        sleep(0.2)
    raise RuntimeError(f"Local integration service did not become ready at {url}")


def launch(stack, command, cwd, env, path, url):
    log = stack.enter_context(path.open("wb"))
    process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def stop():
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)

    stack.callback(stop)
    wait(url)


async def run_target(kind, cases):
    agent = Agent(id=kind, name=kind, version="local-contract", kind=kind, target=kind)
    config = RunRequest(agent_id=kind, dataset_id="integration-contracts", fault_mode="off")
    return [await execute_case("integration", agent, case, config, executor=execute_target) for case in cases]


def context_case(saga_result=None):
    source = "\n".join(f"## Background {index}\n" + ("The office handbook describes schedules and parking. " * 11)
                       for index in range(12))
    if saga_result:
        fault_run = saga_result["observation"]["output"]
        observation = json.dumps({"run": fault_run["run"], "steps": fault_run["steps"],
                                  "attempts": fault_run["attempts"], "quotes": fault_run["external_records"]["quotes"]},
                                 indent=2, sort_keys=True)
    else:
        observation = "Context Compiler contract test document. No SagaAgent run was supplied."
    phrase = "Verified CRM quotation"
    source += f"\n\n## Provider recovery evidence\n{phrase}\n\n{observation}"
    return Case(
        id="compile-trace", name="Compile bounded recovery evidence", category="evidence",
        input={"document": source, "query": "Verified CRM quotation provider recovery evidence",
               "token_budget": 540, "compare_strategies": True, "evidence_phrases": [phrase],
               "recover_omitted": True},
        assertions=[{"type": "required_fields", "fields": [
            "markdown", "metrics.compiled_tokens", "agentprobe_comparison.coverage.tokens",
            "agentprobe_expansion.chunk_id",
        ]}, {"type": "exact_match", "path": "agentprobe_comparison.coverage.evidence", "value": [phrase]}],
    )


def saga_case(mode):
    supported = {
        "baseline": [("task.status", "AWAITING_APPROVAL"), ("crm.record_count", 1)],
        "crm-lost-response": [("task.status", "AWAITING_APPROVAL"), ("crm.record_count", 1)],
        "invalid-inventory": [("task.completed", False), ("task.status", "REJECTED")],
    }
    rules = [{"type": "state_equals", "path": path, "value": value} for path, value in supported[mode]]
    if mode == "crm-lost-response":
        rules.append({"type": "tool_order", "sequence": ["saga.trigger", "saga.resume", "saga.trace"]})
    elif mode == "invalid-inventory":
        rules.append({"type": "exact_match", "path": "error.code", "value": "INVALID_QUANTITY"})
    return Case(id=mode, name=mode.replace("-", " "), input={"scenario": mode}, assertions=rules)


def main():
    parser = argparse.ArgumentParser(description="Run the source-verified integration checks locally.")
    parser.add_argument("--saga", type=Path, help="Checkout of SagaAgent with dependencies installed.")
    parser.add_argument("--context", type=Path, help="Checkout of Context Compiler with dependencies installed.")
    parser.add_argument("--saga-python", default=sys.executable)
    parser.add_argument("--context-python", default=sys.executable)
    parser.add_argument("--output", type=Path, default=Path("benchmarks/results/integrations.json"))
    args = parser.parse_args()
    if not args.saga and not args.context:
        parser.error("Provide at least one isolated local source checkout.")
    log_root = Path(".agentprobe/integration").resolve()
    log_root.mkdir(parents=True, exist_ok=True)
    endpoints = {}
    report = {"started_at": utc(), "saga": [], "context": []}
    work = log_root / uuid4().hex
    work.mkdir()
    with ExitStack() as stack:
        if args.saga:
            url = "http://127.0.0.1:8041"
            launch(stack, [str(Path(args.saga_python).resolve()), "-m", "uvicorn", "app.main:app",
                           "--host", "127.0.0.1", "--port", "8041", "--no-proxy-headers"],
                   args.saga.resolve() / "backend", {
                       **os.environ, "SAGA_DATABASE_URL": f"sqlite+aiosqlite:///{(work / 'saga.db').as_posix()}",
                       "SAGA_HMAC_SECRET": secrets.token_hex(24), "OPENAI_API_KEY": "",
                   }, log_root / "saga.log", url + "/api/agent/capabilities")
            endpoints["saga"] = {"url": url}
            os.environ["AGENTPROBE_HTTP_ENDPOINTS"] = json.dumps(endpoints)
            report["saga"] = asyncio.run(run_target("saga", [saga_case(mode) for mode in (
                "baseline", "crm-lost-response", "invalid-inventory",
            )]))
        if args.context:
            url = "http://127.0.0.1:8042"
            launch(stack, [str(Path(args.context_python).resolve()), "-m", "uvicorn", "backend.app.main:app",
                           "--host", "127.0.0.1", "--port", "8042", "--no-proxy-headers"],
                   args.context.resolve(), {**os.environ, "CC_DATA_DIR": str(work / "context"), "OPENAI_API_KEY": ""},
                   log_root / "context.log", url + "/health")
            endpoints["context"] = {"url": url}
            os.environ["AGENTPROBE_HTTP_ENDPOINTS"] = json.dumps(endpoints)
            saga_result = next((result for result in report["saga"] if result["case_id"] == "crm-lost-response"
                                and result["verdict"] == "PASS"), None)
            report["context"] = asyncio.run(run_target("context", [context_case(saga_result)]))
    report["finished_at"] = utc()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    all_results = report["saga"] + report["context"]
    for result in all_results:
        print(result["agent_id"], result["case_id"], result["verdict"], result["observation"]["error"])
    return int(any(result["verdict"] != "PASS" for result in all_results))


if __name__ == "__main__":
    raise SystemExit(main())
