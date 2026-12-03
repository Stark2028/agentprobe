# AgentProbe

**AI Agent Evaluation & Reliability Infrastructure**

Test intelligently. Trace everything. Trust your agents.

A successful final answer can hide a duplicate CRM write, a skipped approval, or an unsupported citation. AgentProbe evaluates the result and the observable actions that produced it. Run a versioned suite, inspect the evidence behind failed assertions, and use regression gates in CI.

![AgentProbe evaluation console on Windows](docs/images/overview.png)

## What you can do

- Register synthetic fixtures, approved HTTP and MCP targets, and isolated SagaAgent and Context Compiler services.
- Create and version datasets, import JSON or JSONL, and apply declarative YAML assertions.
- Run evaluations with a database-backed worker, per-case deadlines, cancellation and persistent traces.
- Inject seeded faults into simulated providers and inspect commits, retries, approval events and resulting state.
- Compare compatible runs, evaluate configurable release gates, investigate failures, and export reports.
- Use the CLI and AgentProbe’s stdio MCP server without a model API key.

## Windows quickstart

Run these commands from the repository root in PowerShell. Python 3.12 and Node.js 24 were used for verification.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e './backend[test,postgres]'
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe -m agentprobe.db
npm.cmd ci --prefix frontend
```

Start these in three PowerShell terminals, each at the repository root.

```powershell
# Terminal 1
.\.venv\Scripts\python.exe -m uvicorn agentprobe.main:app --host 127.0.0.1 --port 8010 --no-proxy-headers

# Terminal 2
.\.venv\Scripts\python.exe -m agentprobe.worker

# Terminal 3
npm.cmd --prefix frontend run dev
```

Open the [console](http://127.0.0.1:3010), select **Run guided demo**, then compare the two runs that share the lost-response scenario. The reliable fixture verifies one committed quote. The blind-retry fixture creates two. Use **Inspect** on the failed case to see the repeated provider effect and the gate decision. The [OpenAPI UI](http://127.0.0.1:8010/docs) describes the API contracts.

![Failure investigation and trace assertion evidence](docs/images/failed-trace.png)

## Test, benchmark and run from the CLI

```powershell
.\.venv\Scripts\python.exe -m pytest backend/tests -q
.\.venv\Scripts\python.exe -m ruff check backend/agentprobe backend/tests benchmarks integrations tests
.\.venv\Scripts\python.exe -m benchmarks.run_benchmarks --verify
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe tests/e2e/browser_check.py
npm.cmd --prefix frontend run build

.\.venv\Scripts\python.exe -m agentprobe.cli validate evals/quotation.yaml
.\.venv\Scripts\python.exe -m agentprobe.cli agents list
.\.venv\Scripts\python.exe -m agentprobe.cli run --dataset quotation-demo --agent reliable
```

The benchmark runs **50 annotated cases against 10 synthetic variants**, for **500 executions**. The reference passed 49 cases with one inconclusive result. The benchmark detected **9 of 9 targeted mutations**. The blind-retry candidate produced one newly failing case and failed the configured quality gate. [Measured benchmark](benchmarks/results/latest.md) · [Methodology](docs/BENCHMARKS.md)

## Architecture

```mermaid
flowchart LR
  UI[Next.js console] --> API[FastAPI]
  CLI[CLI] --> API
  MCP[AgentProbe MCP] --> DB[(SQLite or PostgreSQL)]
  API --> DB
  DB --> W[Leased worker]
  W --> A[Approved target adapters]
  A --> T[Observable trace]
  T --> E[Typed assertion engine]
  E --> DB
  DB --> R[Regression gate and failure analysis]
  R --> UI
```

The Python backend uses FastAPI, Pydantic, HTTPX, SQLAlchemy, Alembic, PyYAML, JSON Schema and the official MCP SDK. The TypeScript console uses Next.js, React and Lucide. Local testing uses Pytest and Chromium via Playwright.

| Path | Responsibility |
| --- | --- |
| `backend/agentprobe/` | Contracts, evaluator, fixtures, API, worker, adapters, CLI, MCP |
| `backend/migrations/` | Alembic database schema |
| `frontend/` | Console, API client and browser configuration |
| `benchmarks/` | Offline benchmark, reference gate and recorded reports |
| `integrations/` | Isolated real-service integration check |
| `evals/` | Example DSL suite |
| `backend/tests/`, `tests/e2e/` | Backend, MCP and browser checks |
| `docs/` | Setup, architecture, audit and interview materials |

## Integration and deployment

| Guide | Covers |
| --- | --- |
| [Deployment](docs/DEPLOYMENT.md) | Compose, PostgreSQL, environment variables, Vercel and container hosting |
| [MCP setup](docs/MCP_SETUP.md) | Codex stdio configuration, permissions and example calls |
| [Project integrations](docs/INTEGRATIONS.md) | Context Compiler and SagaAgent contracts and local verification |
| [Evaluator and DSL](docs/EVALUATION_ENGINE.md) | Scoring, evidence, ambiguity, assertions and advisory judge |
| [Security](docs/SECURITY.md) | Endpoint allowlists, secret handling and limits |
| [Implementation status](docs/IMPLEMENTATION_STATUS.md) | Verified features and remaining work |
| [Technical audit](docs/TECHNICAL_AUDIT.md) | Test results, benchmark provenance and deployment limitations |
| [Interview guide](docs/INTERVIEW_GUIDE.md) | Project walkthrough, 40+ questions and evidence-backed résumé bullets |
| [Colligence alignment](docs/COLLIGENCE_ALIGNMENT.md) | Each engineering pillar mapped to code and tests |

Documentation and interface ideas are attributed in the [architecture decision record](docs/adr/001-modular-monolith.md). AgentProbe owns its fixture implementations and original benchmark scenarios. The external targets are independent projects. See the [license notice](LICENSE).
