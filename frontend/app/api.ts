export type Agent = {
  id: string; name: string; version: string; kind: string; target: string;
  capabilities: string[];
};
export type Dataset = {
  id: string; name: string; case_count: number; hash: string; versions: string[]; built_in: boolean;
};
export type Case = {id: string; name: string; category: string; [key: string]: unknown};
export type FullDataset = {id: string; name: string; hash: string; cases: Case[]};
export type Run = {
  id: string; status: string; created: string; finished?: string; agent: Agent;
  config: {dataset_id: string; agent_id: string; fault_mode: string};
  dataset_hash: string; dataset_name?: string; message?: string;
};
export type Result = {id: string; case_id: string; status: string; trial: number; trace_id: string | null};
export type Metric = {value: number | null; n: number};
export type Metrics = {
  pass_rate: Metric; task_success: Metric; critical_failures: number;
  latency_ms: {p50: number | null; p95: number | null; n: number};
  verdicts: Record<string, number>; run_count: number;
  tool_correctness: Metric; evidence_coverage: Metric; recovery_success: Metric; memory_consistency: Metric;
  tokens: {provider_reported: Metric; estimated: Metric}; cost_usd: {sum: number; n: number} | null;
};
export type RunDetail = Run & {cases: Result[]; progress: {resolved: number; total: number}; metrics?: Metrics};
export type Event = {
  sequence: number; span_id: string; parent_span_id: string | null; kind: string;
  name: string; status: string; at: string; data: Record<string, unknown>;
};
export type Assertion = {
  type: string; verdict: string; explanation: string; severity: string; span_ids: string[];
};
export type Trace = {
  case_name: string; trace_id: string; run_id: string; agent_id: string; agent_version: string;
  verdict: string; latency_ms: number; critical_failures: number; events: Event[]; assertions: Assertion[];
  observation: {state: Record<string, unknown>; output: unknown; error: string | null};
};
export type Comparison = {
  id: string; mode: string; baseline: Metrics; candidate: Metrics; regression_rate: Metric;
  changes: {case_id: string; trial: number; previous: string; current: string; classification: string;
            trace_id: string | null}[];
  quality_gate: {passed: boolean; reasons: string[]};
};
export type Failure = {
  trace_id: string; case_name: string; signature: string[]; agent_id: string; created: string; remediation: string;
};
export type Investigation = {
  method: string; first_observed_violation: Event | null; remediation: string; confidence: string;
  uncertainty: string; resulting_state: Record<string, unknown>;
};
export type Benchmark = {
  cases: number; dataset_hash: string; started_at: string; executions: number;
  detected: number; mutation_count: number; evaluator_version: string;
  agents: Record<string, Metrics & {name: string}>;
};

export async function api<T>(path: string, token = "", method = "GET", body?: unknown): Promise<T> {
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = "Bearer " + token;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("/gateway" + path, {
    method, headers, body: body === undefined ? undefined : JSON.stringify(body),
    cache: "no-store", credentials: "same-origin",
  });
  if (!response.ok) {
    const value = await response.json().catch(() => null);
    throw new Error(value?.error?.message ?? "AgentProbe API is unavailable (" + response.status + ").");
  }
  return response.status === 204 ? (undefined as T) : response.json();
}

export const active = (status: string) => status === "RUNNING" || status === "QUEUED";
export const pretty = (value: unknown) => JSON.stringify(value, null, 2);
export const pct = (value: number | null | undefined) => value == null ? "—" : (value * 100).toFixed(0) + "%";
export const label = (value: string) => value.replace(/_/g, " ");
export const ms = (value: number | null | undefined) => value == null ? "—" : value.toFixed(1) + " ms";

export function download(name: string, value: unknown) {
  const url = URL.createObjectURL(new Blob([pretty(value)], {type: "application/json"}));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
