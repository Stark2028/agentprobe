import argparse
import json
import os
import sys
import time
from pathlib import Path

import httpx

from .dsl import compile_spec
from .store import TERMINAL


def api_client():
    token = os.getenv("AGENTPROBE_API_TOKEN")
    return httpx.Client(
        base_url=os.getenv("AGENTPROBE_API_URL", "http://127.0.0.1:8010"),
        headers={"Authorization": f"Bearer {token}"} if token else {},
        timeout=20, follow_redirects=False, trust_env=False,
    )


def call(client, method, path, **kwargs):
    response = client.request(method, path, **kwargs)
    if response.is_error:
        try:
            message = response.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            message = "AgentProbe request failed."
        raise ValueError(message)
    return response.json()


def command_parser():
    parser = argparse.ArgumentParser(description="AgentProbe evaluation CLI.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate").add_argument("file", type=Path)
    commands.add_parser("agents").add_argument("action", choices=["list"])
    commands.add_parser("datasets").add_argument("action", choices=["list"])
    run = commands.add_parser("run")
    run.add_argument("--dataset", required=True)
    run.add_argument("--agent", required=True)
    run.add_argument("--case", action="append", default=[])
    run.add_argument("--trials", type=int, default=1)
    run.add_argument("--queue-only", action="store_true")
    for kind in ("results", "gate", "export", "cancel"):
        cmd = commands.add_parser(kind)
        cmd.add_argument("--run-id", required=True)
        if kind == "export":
            cmd.add_argument("--format", choices=["json"], default="json")
    match = commands.add_parser("compare")
    match.add_argument("--baseline", required=True)
    match.add_argument("--candidate", required=True)
    return parser


def operate(client, args):
    action = args.command
    if action in {"agents", "datasets"}:
        return call(client, "GET", f"/api/{action}"), 0
    if action == "run":
        result = call(client, "POST", "/api/evaluations/run", json={
            "agent_id": args.agent, "dataset_id": args.dataset, "case_ids": args.case, "trials": args.trials,
        })
        if args.queue_only:
            return result, 0
        deadline = time.monotonic() + 125
        while result["status"] not in TERMINAL:
            if time.monotonic() > deadline:
                raise ValueError(f"Timed out waiting for run {result['id']}.")
            time.sleep(0.25)
            result = call(client, "GET", f"/api/evaluations/{result['id']}", params={"detail": "false"})
        report = call(client, "GET", f"/api/evaluations/{result['id']}")
        return report, 0 if report["status"] == "COMPLETED" and not any(
            case["status"] in {"FAIL", "ERROR"} for case in report["cases"]) else 1
    if action == "compare":
        report = call(client, "POST", "/api/comparisons", json={
            "baseline_id": args.baseline, "candidate_id": args.candidate,
        })
        return report, 0 if report["quality_gate"]["passed"] else 1
    if action == "gate":
        report = call(client, "POST", "/api/quality-gates/evaluate", json={"run_id": args.run_id})
        return report, 0 if report["passed"] else 1
    method = "POST" if action == "cancel" else "GET"
    suffix = "/cancel" if action == "cancel" else ""
    return call(client, method, f"/api/evaluations/{args.run_id}{suffix}"), 0


def render(result):
    if isinstance(result, list):
        return "\n".join(f"{item.get('id', ''):22} {item.get('name', '')}" for item in result)
    if "progress" in result:
        progress = result["progress"]
        verdicts = result.get("metrics", {}).get("verdicts", {})
        counts = " · ".join(f"{name} {count}" for name, count in verdicts.items())
        return f"{result['id']}  {result['status']}  {progress['resolved']}/{progress['total']}  {counts}"
    if "quality_gate" in result or "passed" in result:
        gate = result.get("quality_gate", result)
        return "\n".join(["Quality gate " + ("passed" if gate["passed"] else "failed"), *gate["reasons"]])
    return json.dumps(result, indent=2)


def main():
    args = command_parser().parse_args()
    try:
        if args.command == "validate":
            assertions = compile_spec(args.file.read_text(encoding="utf-8"))
            result, code = {"valid": True, "assertions": [item.type for item in assertions]}, 0
        else:
            with api_client() as client:
                workspace = os.getenv("AGENTPROBE_SESSION")
                session_file = Path(".agentprobe/cli-session")
                if not workspace and not os.getenv("AGENTPROBE_API_TOKEN") and session_file.is_file():
                    workspace = session_file.read_text(encoding="utf-8").strip()
                if workspace:
                    client.cookies.set("agentprobe_session", workspace)
                call(client, "GET", "/api/session")
                session = client.cookies.get("agentprobe_session")
                if session and not workspace and not os.getenv("AGENTPROBE_API_TOKEN"):
                    session_file.parent.mkdir(parents=True, exist_ok=True)
                    session_file.write_text(session + "\n", encoding="utf-8")
                result, code = operate(client, args)
        print(json.dumps(result, indent=2) if args.json or args.command == "export" else render(result))
        return code
    except (ValueError, OSError, httpx.HTTPError) as exc:
        print(f"AgentProbe error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
