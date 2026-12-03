# Codex MCP setup

Initialize the AgentProbe database and start the worker. Set the stdio server command in Codex MCP configuration. Change both paths to your workspace and use an absolute database path so the Codex working directory does not change the selected database. [Codex MCP documentation](https://learn.chatgpt.com/docs/extend/mcp?surface=cli)

```toml
[mcp_servers.agentprobe]
command = 'C:\path\to\AgentProbe\.venv\Scripts\python.exe'
args = ['-m', 'agentprobe.mcp_server']

[mcp_servers.agentprobe.env]
AGENTPROBE_DATABASE_URL = 'sqlite:///C:/path/to/AgentProbe/.agentprobe/agentprobe.db'
AGENTPROBE_MCP_WRITE = '0'
```

The default stdio owner is `local-mcp`. It can read seeded datasets and results created in that workspace. Set `AGENTPROBE_MCP_WRITE = '1'` to enable bounded synthetic execution. The process is trusted local access and has the same OS rights as the launching client. Use a separate local database for an MCP client you do not trust with the operator workspace.

Try `list_agents`, then `list_datasets`. With execution enabled, call `run_evaluation` using `{"agent_id":"reliable","dataset_id":"quotation-demo","case_ids":["crm-lost-response"]}`. Poll `get_evaluation_status` with the returned run ID, then call `get_execution_trace` with a resolved case’s trace ID. `validate_evaluation_spec`, `get_evaluation_results`, `inspect_failed_case`, `compare_evaluation_runs`, `get_regression_report` and `search_failure_memory` support CI and investigation workflows.

To evaluate a separate stdio MCP server, set `AGENTPROBE_MCP_COMMANDS` in the API and worker environments. Map a target ID to an absolute executable, fixed argument array, and allowed tools. Register an agent with `kind: "mcp"`, the configured target ID and an allowed `tool`.

For authenticated Streamable HTTP, configure the fixed endpoint and a `token_env` in `AGENTPROBE_HTTP_ENDPOINTS`. List allowed tools under the same target ID in `AGENTPROBE_MCP_HTTP_TOOLS`, then register the agent with `mcp_transport: "streamable_http"`. Both transports negotiate through the SDK, validate discovered tool schemas, and invoke only the selected tool.
