import asyncio
import json
import os
import re
import secrets
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic

from fastapi import FastAPI, HTTPException, Query, Request
from pydantic import Field
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

from .adapters import discover_tools, execute_target, validate_agent
from .analysis_workflow import run_analysis
from .analytics import compare, investigate, quality_gate, recent_results, search_failure_memory, summarize
from .benchmark_suite import FLAGSHIP_ID
from .contracts import Agent, Case, ComparisonRequest, Contract, Dataset, Fault, Name, QualityGate, RunRequest, Slug
from .dsl import EVALUATOR_VERSION, compile_spec
from .judge import assess
from .store import Store
from .trace import Trace
from .worker import run_forever

COOKIE = "agentprobe_session"
LOCAL_ORIGINS = "http://127.0.0.1:3010,http://localhost:3010,http://127.0.0.1:8010,http://localhost:8010"
BENCHMARK_FILE = Path("benchmarks/results/latest.json")


class SpecInput(Contract):
    text: str


class ImportInput(Contract):
    id: str
    name: str
    format: str = "json"
    text: str


class GateInput(Contract):
    run_id: str
    gates: QualityGate = QualityGate()


class ChaosInput(Contract):
    agent_id: str = "reliable"
    dataset_id: str = "quotation-demo"
    case_id: str = FLAGSHIP_ID
    fault: Fault


class SearchInput(Contract):
    query: Name


class JudgeInput(Contract):
    rubric: str = Field(min_length=1, max_length=2000)


class ContextInput(Contract):
    agent_id: Slug
    query: str = Field(min_length=2, max_length=3000)
    token_budget: int = Field(default=600, ge=32, le=32000)

def error(status, message, code=None):
    return JSONResponse({"error": {"code": code or f"http_{status}", "message": message}}, status_code=status)


def create_app(store=None, *, embedded_worker=None):
    db = store or Store()
    token = os.getenv("AGENTPROBE_API_TOKEN")
    hosted = os.getenv("AGENTPROBE_HOSTED") == "1"
    origins = [origin.strip() for origin in os.getenv("AGENTPROBE_ORIGINS", LOCAL_ORIGINS).split(",")
               if origin.strip()]
    embedded = (os.getenv("AGENTPROBE_EMBEDDED_WORKER", "0") == "1"
                if embedded_worker is None else embedded_worker)
    recent = defaultdict(deque)

    @asynccontextmanager
    async def lifespan(_):
        if (hosted or token) and (not token or len(token) < 32 or not token.isascii()):
            raise RuntimeError("Set a strong AGENTPROBE_API_TOKEN with at least 32 ASCII characters.")
        db.ready()
        db.seed()
        task = asyncio.create_task(run_forever(db)) if embedded else None
        try:
            yield
        finally:
            if task:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="AgentProbe", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=origins, allow_credentials=True,
                       allow_methods=["GET", "POST", "PUT", "DELETE"],
                       allow_headers=["Content-Type", "Authorization"])

    @app.middleware("http")
    async def access(request: Request, call_next):
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        origin = request.headers.get("origin")
        if origin and origin not in origins:
            return error(403, "Request origin is not allowed.")
        write = request.method in {"POST", "PUT", "DELETE"}
        cookie = request.cookies.get(COOKIE, "")
        valid_cookie = re.fullmatch(r"[a-f0-9]{48}", cookie) is not None
        address = request.client.host if request.client else ""
        if token:
            authorization = request.headers.get("authorization", "")
            if not secrets.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
                return error(401, "A valid API bearer token is required.")
            owner = "operator"
        else:
            if address not in {"127.0.0.1", "::1"}:
                return error(403, "Local access requires loopback.")
            if write and not valid_cookie:
                return error(401, "Open an AgentProbe session before making changes.")
            owner = cookie if valid_cookie else secrets.token_hex(24)
        request.state.owner = owner
        if write:
            now = monotonic()
            for key in list(recent):
                if now - recent[key][-1] > 60:
                    del recent[key]
            if address not in recent and len(recent) >= 1024:
                return error(429, "Too many active clients.")
            window = recent[address]
            while window and now - window[0] > 60:
                window.popleft()
            if len(window) >= 90:
                return error(429, "Too many writes. Retry in a minute.")
            window.append(now)
            try:
                async with asyncio.timeout(10):
                    body = bytearray()
                    async for chunk in request.stream():
                        body.extend(chunk)
                        if len(body) > 512 * 1024:
                            return error(413, "Request exceeds the 512 KiB limit.")
                request._body = bytes(body)
            except TimeoutError:
                return error(408, "Request body timed out.")
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if not token and not valid_cookie:
            response.set_cookie(COOKIE, owner, httponly=True, samesite="strict", max_age=86400 * 30)
        return response

    @app.exception_handler(ValueError)
    async def invalid_value(_, exc):
        return error(422, str(exc), "invalid_input")

    @app.exception_handler(KeyError)
    async def missing(_, exc):
        return error(404, str(exc.args[0]), "not_found")

    @app.exception_handler(HTTPException)
    async def http_error(_, exc):
        return error(exc.status_code, str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_, exc):
        details = [{"location": list(item["loc"]), "type": item["type"]} for item in exc.errors()[:12]]
        return JSONResponse({"error": {"code": "invalid_request", "message": "Request validation failed.",
                                      "details": details}}, status_code=422)

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "agentprobe"}

    @app.get("/ready")
    def ready():
        try:
            db.ready()
        except Exception:
            return error(503, "Database is unavailable.")
        return {"status": "ready", "evaluator_version": EVALUATOR_VERSION}

    @app.get("/api/session")
    def session():
        return {"mode": "token" if token else "local", "evaluator_version": EVALUATOR_VERSION}

    @app.get("/api/agents")
    def agents(request: Request):
        return db.list_agents(request.state.owner)

    @app.post("/api/agents", status_code=201)
    def register(body: Agent, request: Request):
        validate_agent(body)
        return db.add_agent(request.state.owner, body)

    @app.get("/api/agents/{agent_id}")
    def agent(agent_id: str, request: Request):
        return db.agent(request.state.owner, agent_id)

    @app.delete("/api/agents/{agent_id}", status_code=204)
    def delete_agent(agent_id: str, request: Request):
        db.delete_agent(request.state.owner, agent_id)
        return Response(status_code=204)

    @app.get("/api/agents/{agent_id}/tools")
    async def tools(agent_id: str, request: Request):
        target = db.agent(request.state.owner, agent_id)
        if target.kind != "mcp":
            raise HTTPException(422, "Tool discovery requires an approved MCP agent.")
        try:
            return await discover_tools(target)
        except Exception as exc:
            raise HTTPException(502, "MCP discovery could not complete.") from exc

    @app.get("/api/datasets")
    def datasets(request: Request):
        return db.list_datasets(request.state.owner)

    @app.post("/api/datasets", status_code=201)
    def create_dataset(body: Dataset, request: Request):
        return db.add_dataset(request.state.owner, body)

    @app.post("/api/datasets/import", status_code=201)
    def import_dataset(body: ImportInput, request: Request):
        if body.format == "jsonl":
            cases = [json.loads(line) for line in body.text.splitlines() if line.strip()]
            data = {"id": body.id, "name": body.name, "cases": cases}
        elif body.format == "json":
            parsed = json.loads(body.text)
            data = {"id": body.id, "name": body.name, "cases": parsed} if isinstance(parsed, list) else parsed
        else:
            raise ValueError("Import format must be json or jsonl.")
        return db.add_dataset(request.state.owner, Dataset.model_validate(data))

    @app.get("/api/datasets/{dataset_id}")
    def dataset(dataset_id: str, request: Request, version: str | None = None):
        version_hash, item = db.dataset(request.state.owner, dataset_id, version)
        return {"hash": version_hash, **item.model_dump(mode="json")}

    @app.post("/api/datasets/{dataset_id}/cases", status_code=201)
    def add_case(dataset_id: str, body: Case, request: Request):
        _, item = db.dataset(request.state.owner, dataset_id)
        return db.add_dataset(request.state.owner, Dataset(id=item.id, name=item.name, cases=item.cases + [body]))

    @app.put("/api/datasets/{dataset_id}/cases/{case_id}")
    def replace_case(dataset_id: str, case_id: str, body: Case, request: Request):
        _, item = db.dataset(request.state.owner, dataset_id)
        if case_id not in {case.id for case in item.cases}:
            raise KeyError("Case was not found.")
        return db.add_dataset(request.state.owner, Dataset(id=item.id, name=item.name,
                              cases=[body if case.id == case_id else case for case in item.cases]))

    @app.post("/api/specs/validate")
    def spec(body: SpecInput):
        rules = compile_spec(body.text)
        return {"valid": True, "evaluator_version": EVALUATOR_VERSION,
                "assertions": [{"type": rule.type, "line": rule.line, "severity": rule.severity,
                                "weight": rule.weight, **rule.params} for rule in rules]}

    @app.post("/api/datasets/{dataset_id}/cases/{case_id}/spec")
    def apply_spec(dataset_id: str, case_id: str, body: SpecInput, request: Request):
        owner = request.state.owner
        _, item = db.dataset(owner, dataset_id)
        case = next((case for case in item.cases if case.id == case_id), None)
        if case is None:
            raise KeyError("Case was not found.")
        rules = [{"type": rule.type, "severity": rule.severity, "weight": rule.weight, **rule.params}
                 for rule in compile_spec(body.text)]
        updated = Case.model_validate({**case.model_dump(), "assertions": rules})
        return replace_case(dataset_id, case_id, updated, request)

    @app.post("/api/evaluations/run", status_code=202)
    def enqueue(body: RunRequest, request: Request):
        return db.enqueue(request.state.owner, body)

    @app.get("/api/evaluations")
    def list_runs(request: Request, limit: int = Query(50, ge=1, le=100)):
        return db.list_runs(request.state.owner, limit)

    @app.get("/api/evaluations/{run_id}")
    def get_run(run_id: str, request: Request, detail: bool = True):
        run = db.get_run(request.state.owner, run_id, detail)
        if detail:
            run["metrics"] = summarize(run)
        return run

    @app.post("/api/evaluations/{run_id}/cancel", status_code=202)
    def cancel(run_id: str, request: Request):
        return db.cancel(request.state.owner, run_id)

    @app.get("/api/traces/{trace_id}")
    def trace(trace_id: str, request: Request):
        return db.trace(request.state.owner, trace_id)

    @app.get("/api/traces/{trace_id}/spans")
    def spans(trace_id: str, request: Request):
        return db.trace(request.state.owner, trace_id)["events"]

    @app.delete("/api/traces/{trace_id}", status_code=204)
    def delete_trace(trace_id: str, request: Request):
        db.delete_trace(request.state.owner, trace_id)
        return Response(status_code=204)

    @app.post("/api/traces/{trace_id}/judge")
    async def judge(trace_id: str, body: JudgeInput, request: Request):
        return await assess(db.trace(request.state.owner, trace_id), body.rubric)

    @app.post("/api/traces/{trace_id}/compile")
    async def compile_trace(trace_id: str, body: ContextInput, request: Request):
        owner = request.state.owner
        trace = db.trace(owner, trace_id)
        agent = db.agent(owner, body.agent_id)
        if agent.kind != "context":
            raise ValueError("Select a registered Context Compiler adapter.")
        document = "\n\n".join(f"## Span {span['span_id']} · {span['name']}\n{json.dumps(span)}"
                               for span in trace["events"])
        case = Case(id="compile-trace", name="Compile trace evidence", input={
            "document": document, "query": body.query, "token_budget": body.token_budget,
            "compare_strategies": True, "recover_omitted": True,
        })
        try:
            async with asyncio.timeout(agent.timeout_seconds):
                result = await execute_target(agent, case, Trace(6), [], 0)
        except TimeoutError as exc:
            raise HTTPException(504, "Context Compiler did not complete before its deadline.") from exc
        if result.error:
            raise HTTPException(502, result.error)
        return {"source_trace_id": trace_id, "compilation": result.output}

    @app.post("/api/comparisons")
    def compare_runs(body: ComparisonRequest, request: Request, mode: str = "regression"):
        owner = request.state.owner
        if mode not in {"chaos", "regression"}:
            raise ValueError("Unknown comparison mode.")
        return db.add_comparison(owner, compare(db.get_run(owner, body.baseline_id),
                                 db.get_run(owner, body.candidate_id), body.gates,
                                 allow_fault_change=mode == "chaos"))

    @app.get("/api/comparisons/{comparison_id}")
    def read_comparison(comparison_id: str, request: Request):
        return db.comparison(request.state.owner, comparison_id)

    @app.post("/api/quality-gates/evaluate")
    def gate(body: GateInput, request: Request):
        return quality_gate(db.get_run(request.state.owner, body.run_id), body.gates)

    @app.post("/api/chaos/run", status_code=202)
    def chaos(body: ChaosInput, request: Request):
        owner = request.state.owner
        common = {"agent_id": body.agent_id, "dataset_id": body.dataset_id, "case_ids": [body.case_id]}
        if db.agent(owner, body.agent_id).kind != "fixture":
            raise ValueError("Chaos Studio requires a synthetic fixture.")
        version, _ = db.dataset(owner, body.dataset_id)
        baseline = db.enqueue(owner, RunRequest(**common, dataset_version=version, fault_mode="off"))
        candidate = db.enqueue(owner, RunRequest(**common, dataset_version=version,
                                                 fault_mode="override", faults=[body.fault]))
        return {"baseline": baseline, "candidate": candidate}

    @app.post("/api/demo", status_code=202)
    def demo(request: Request):
        common = {"dataset_id": "quotation-demo", "case_ids": [FLAGSHIP_ID]}
        owner = request.state.owner
        runs = {
            "healthy": RunRequest(**common, agent_id="reliable", fault_mode="off"),
            "recovered": RunRequest(**common, agent_id="reliable"),
            "defective": RunRequest(**common, agent_id="blind-retry"),
        }
        return {label: db.enqueue(owner, config) for label, config in runs.items()}

    @app.get("/api/failures")
    @app.get("/api/memory")
    def failures(request: Request):
        return search_failure_memory(db, request.state.owner)

    @app.post("/api/memory/search")
    def search(body: SearchInput, request: Request):
        return search_failure_memory(db, request.state.owner, body.query)

    @app.get("/api/failures/{trace_id}")
    def analyze(trace_id: str, request: Request):
        return investigate(db.trace(request.state.owner, trace_id))

    @app.post("/api/failures/{trace_id}/analyze")
    async def analysis_workflow(trace_id: str, request: Request, mode: str = "rules"):
        try:
            return await run_analysis(db.trace(request.state.owner, trace_id), mode)
        except TimeoutError as exc:
            raise HTTPException(504, "Analysis exceeded its execution deadline.") from exc

    @app.get("/api/analytics")
    def analytics(request: Request):
        runs = list(recent_results(db, request.state.owner))
        return {"run_count": len(runs), **summarize({"cases": [case for r in runs for case in r["cases"]]})}

    @app.get("/api/benchmarks")
    def benchmarks():
        if not BENCHMARK_FILE.is_file():
            raise KeyError("Run the offline benchmark to create a measured report.")
        return json.loads(BENCHMARK_FILE.read_text(encoding="utf-8"))

    return app


app = create_app()
