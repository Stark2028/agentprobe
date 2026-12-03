# ADR 001 · Modular monolith with a database-backed worker

FastAPI and the worker share strict contracts and SQLAlchemy persistence. The worker claims a job with a guarded update and writes results under a fencing token. SQLite supports local development and PostgreSQL is the deployment target. External executions with ambiguous outcomes require manual investigation after interruption.

Context Compiler exposes compile, search and expand over HTTP with cookie-scoped corpus access and equivalent MCP operations. SagaAgent exposes a separate runtime with an independently observable provider ledger. Their source contracts inform adapters while AgentProbe owns the evaluator and normalizes observations.

The [MCP SDK](https://github.com/modelcontextprotocol/python-sdk/tree/v1.x) defines tool discovery and invocation. [OpenTelemetry](https://opentelemetry.io/) informs trace and span identifiers. [Temporal](https://docs.temporal.io/) is an optional future executor. [LangChain](https://docs.langchain.com/), [Langfuse](https://langfuse.com/), [OpenAI Evals](https://github.com/openai/evals) and [Promptfoo](https://www.promptfoo.dev/) inform typed workflow stages, trace-linked evaluation, benchmark provenance and CI gating.
