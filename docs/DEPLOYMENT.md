# Deployment

The [README](../README.md) contains the exact local Windows commands. Use a separate database URL for disposable verification runs. If you previously created a database via `agentprobe.db` before applying migrations, compare its schema with the initial migration before stamping, or use a fresh database URL and apply Alembic first.

## Docker Compose

Start Docker Desktop using its Linux container engine. In PowerShell, supply a URL-safe random database password and an independently generated API token. These commands create process-scoped values. Preserve them securely if the database must be restarted with existing credentials.

```powershell
$env:AGENTPROBE_DB_PASSWORD = [Guid]::NewGuid().ToString('N')
$env:AGENTPROBE_API_TOKEN = [Guid]::NewGuid().ToString('N') + [Guid]::NewGuid().ToString('N')
docker compose config --quiet
docker compose up --build
```

Open the [console](http://127.0.0.1:3010) and enter the API token from your process environment. The compose file starts PostgreSQL, a one-shot migration, FastAPI, an evaluation worker and Next.js. It publishes only the frontend loopback port and persists the database in a named volume. Use `docker compose down` to stop services while preserving the volume.

## Environment

| Variable | Use |
| --- | --- |
| `AGENTPROBE_DATABASE_URL` | SQLite file or PostgreSQL SQLAlchemy URL using `postgresql+psycopg` |
| `AGENTPROBE_API_TOKEN` | Strong server-side bearer token for hosted mode |
| `AGENTPROBE_HOSTED` | Set to `1` for hosted endpoint policy and required authentication |
| `AGENTPROBE_ORIGINS` | Comma-separated exact browser origins |
| `AGENTPROBE_BACKEND_URL` | Server-side Next.js rewrite destination. Set before building |
| `AGENTPROBE_API_URL` | CLI base URL. Defaults to loopback port 8010 |
| `AGENTPROBE_SESSION` | Optional CLI local-session cookie value. CLI otherwise initializes a private local scope |
| `AGENTPROBE_EMBEDDED_WORKER` | Explicit development-only in-process worker switch |
| `AGENTPROBE_HTTP_ENDPOINTS` | JSON map of target IDs to URLs and optional `token_env` |
| `AGENTPROBE_TARGET_*` | Server-only bearer values named by an endpoint configuration |
| `AGENTPROBE_MCP_COMMANDS` | JSON map of operator-approved commands and tools |
| `AGENTPROBE_MCP_HTTP_TOOLS` | JSON map of approved Streamable HTTP target IDs to tool names |
| `AGENTPROBE_MCP_WRITE` | Set to `1` for bounded fixture execution through stdio MCP |
| `AGENTPROBE_JUDGE_URL`, `AGENTPROBE_JUDGE_MODEL`, `AGENTPROBE_JUDGE_API_KEY` | Optional advisory model judge |
| `AGENTPROBE_OTLP_TRACES_URL` | Optional OTLP/HTTP traces endpoint. Install `./backend[telemetry]` first |
| `AGENTPROBE_TRACE_RETENTION_DAYS` | Worker trace expiry in days. Defaults to 0, which disables automatic expiry |

## Vercel and container hosting

Deploy the `frontend/` project to Vercel with `AGENTPROBE_BACKEND_URL` set to your HTTPS ingress. Run the backend and worker as separate processes on a container-capable host such as Lightsail. Use a managed or separately secured PostgreSQL service. Run migrations once before deploying the API and worker. Keep the database port private and use backups, an authenticated TLS ingress and a restricted operator token. Allow the deployed frontend origin in `AGENTPROBE_ORIGINS`.

The frontend rewrite contains the backend URL. Keep provider credentials out of frontend environment variables and supply bearer authentication via the console at runtime. Configure reverse-proxy request limits and logs with auth headers redacted. Install optional dependencies on the components that actually use them.

No cloud infrastructure was provisioned in this workspace.
