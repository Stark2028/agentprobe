"use client";

import {useCallback, useEffect, useState} from "react";
import type {FormEvent, ReactNode} from "react";
import {
  Activity, ArrowDownToLine, ArrowRight, Boxes, Braces, Check, ChevronRight, CircleHelp, FlaskConical,
  GitCompareArrows, GitFork, LayoutDashboard, ListChecks, Moon, Play, Plug, Radio, RefreshCw, Search,
  SquareTerminal, Sun, Waypoints, Workflow, Zap,
} from "lucide-react";
import {
  active, api, download, label, ms, pct, pretty,
} from "./api";
import type {
  Agent, Benchmark, Comparison, Dataset, Event, Failure, FullDataset, Investigation, Metrics, Run, RunDetail, Trace,
} from "./api";

const navigation = [
  {title: "Workspace", pages: [
    {id: "overview", name: "Overview", icon: LayoutDashboard},
    {id: "agents", name: "Agent registry", icon: Boxes},
    {id: "datasets", name: "Dataset studio", icon: Braces},
    {id: "runs", name: "Evaluation runs", icon: ListChecks},
    {id: "traces", name: "Trace explorer", icon: Workflow},
  ]},
  {title: "Reliability", pages: [
    {id: "chaos", name: "Chaos Studio", icon: Zap},
    {id: "regression", name: "Regression center", icon: GitCompareArrows},
    {id: "models", name: "Model comparison", icon: Activity},
    {id: "memory", name: "Failure memory", icon: Search},
    {id: "graph", name: "Knowledge graph", icon: Waypoints},
    {id: "benchmarks", name: "Benchmark lab", icon: FlaskConical},
  ]},
  {title: "Developer", pages: [
    {id: "mcp", name: "MCP integration", icon: Plug},
    {id: "guide", name: "Quickstart", icon: CircleHelp},
  ]},
];
const pages = navigation.flatMap(group => group.pages);

function Badge({value}: {value: string}) {
  const tone = /^(PASS|COMPLETED|ok|verified|granted|committed)$/i.test(value) ? "good"
    : /FAIL|error|unverified/i.test(value) ? "bad" : /inconclusive|queued|injected|running/i.test(value) ? "warn" : "";
  return <span className={"badge " + tone}><i />{label(value)}</span>;
}

function Heading({title, subtitle, action}: {title: string; subtitle?: string; action?: ReactNode}) {
  return <div className="heading"><div><h1>{title}</h1>{subtitle && <p>{subtitle}</p>}</div>{action}</div>;
}

function Empty({children}: {children: ReactNode}) {
  return <div className="empty">{children}</div>;
}

function Json({value}: {value: unknown}) {
  return <pre className="json">{pretty(value)}</pre>;
}

function RunRows({runs, open}: {runs: Run[]; open: (id: string) => void}) {
  if (!runs.length) return <Empty>No runs yet. Start an evaluation to record the first trace.</Empty>;
  return <div className="table-scroll"><table><thead><tr><th>Run</th><th>Agent</th><th>Dataset</th><th>Status</th><th>Created</th></tr></thead>
    <tbody>{runs.map(run => <tr key={run.id}>
      <td><button className="plain text-link mono" onClick={() => open(run.id)}>{run.id.slice(0, 8)} <ChevronRight size={14}/></button></td>
      <td>{run.agent.name}</td><td className="mono">{run.config.dataset_id}</td><td><Badge value={run.status}/></td>
      <td className="muted">{new Date(run.created).toLocaleString(undefined, {month: "short", day: "numeric", hour: "numeric", minute: "2-digit"})}</td>
    </tr>)}</tbody></table></div>;
}

const sampleCase = {
  id: "quote-smoke", name: "Quotation completes", category: "output",
  input: {task: "Prepare a quote for 5 units", quantity: 5},
  expected: {task_completed: true, max_tool_calls: 5},
  assertions: [{type: "no_duplicate_effects", severity: "critical"}],
};
const sampleSpec = [
  "name: quotation-evaluation", "version: 1", "assertions:",
  "  - type: tool_called", "    tool: check_inventory",
  "  - type: no_duplicate_effects", "    severity: critical",
].join("\n");

function TraceView({trace, report, investigate}: {trace: Trace; report: Investigation | null; investigate: () => void}) {
  const [selected, setSelected] = useState<string>("");
  const [filter, setFilter] = useState("");
  const events = trace.events.filter(event => (event.name + " " + event.kind + " " + event.status).toLowerCase().includes(filter.toLowerCase()));
  const detail = trace.events.find(event => event.span_id === selected) ?? events[0];
  return <>
    <div className="section-head"><div><h2>{trace.case_name}</h2><p className="mono muted">{trace.trace_id}</p></div><Badge value={trace.verdict}/></div>
    <div className="facts"><span>Agent <b>{trace.agent_id}</b></span><span>Duration <b>{ms(trace.latency_ms)}</b></span><span>Events <b>{trace.events.length}</b></span><span>Critical failures <b>{trace.critical_failures}</b></span></div>
    <div className="trace-grid">
      <section className="panel">
        <div className="section-head"><h2>Execution timeline</h2></div>
        <label className="search"><Search size={16}/><input aria-label="Filter events" placeholder="Filter events" value={filter} onChange={e => setFilter(e.target.value)}/></label>
        {events.length ? <ol className="timeline">{events.map(event => <li key={event.span_id}
          className={event.parent_span_id && event.parent_span_id !== trace.events[0].span_id ? "child" : ""}>
          <button className={detail?.span_id === event.span_id ? "event selected" : "event"} onClick={() => setSelected(event.span_id)}>
            <span className="mono event-index">{String(event.sequence).padStart(2, "0")}</span>
            <span><strong>{event.name}</strong><small>{label(event.kind)}</small></span><Badge value={event.status}/>
          </button>
        </li>)}</ol> : <Empty>No matching events.</Empty>}
      </section>
      <div className="stack"><section className="panel"><div className="section-head"><h2>Span inspector</h2></div>
        {detail ? <><p className="mono muted">{detail.span_id} · {new Date(detail.at).toLocaleTimeString()}</p>
          <Json value={detail.data}/></> : <Empty>Select a captured event.</Empty>}
      </section><section className="panel"><div className="section-head"><h2>Observable state</h2></div><Json value={trace.observation.state}/></section></div>
    </div>
    <section className="panel">
      <div className="section-head"><h2>Assertion results</h2><button className="button secondary" onClick={investigate}>Investigate</button></div>
      <div className="assertions">{trace.assertions.map((item, index) => <div className="assertion" key={index}>
        <Badge value={item.verdict}/><div><strong>{label(item.type)}</strong> <small>{item.severity}</small><p>{item.explanation}</p></div>
        {item.span_ids[0] && <button className="plain text-link" onClick={() => {setFilter(""); setSelected(item.span_ids[0]);}}>Select evidence</button>}
      </div>)}</div>
    </section>
    {report && <section className="panel"><div className="section-head"><h2>Failure investigation</h2><span className="muted">{report.method}</span></div>
      <p>{report.remediation}</p><p className="muted">{report.uncertainty}</p>
      <Json value={report.first_observed_violation ?? {confidence: report.confidence}}/>
    </section>}
  </>;
}

function Graph({trace}: {trace: Trace}) {
  const tools = Array.from(new Set(trace.events.filter(e => e.kind === "tool_call").map(e => e.name)));
  const assertions = trace.assertions.filter(a => a.verdict !== "PASS");
  const evidence = trace.events.filter(e => e.kind === "evidence" || e.kind === "fault" || e.kind === "effect");
  return <section className="panel"><div className="section-head"><h2>{trace.case_name}</h2><Badge value={trace.verdict}/></div>
    <div className="graph">
      <div><h3>Agent</h3><span>{trace.agent_id}</span></div><ArrowRight aria-hidden/>
      <div><h3>Trace</h3><span className="mono">{trace.trace_id.slice(0, 8)}</span></div><ArrowRight aria-hidden/>
      <div><h3>Observed relationships</h3>
        {tools.map(tool => <span key={tool}>Invoked · {tool}</span>)}
        {evidence.map(item => <span key={item.span_id}>{label(item.kind)} · {item.name}</span>)}
        {assertions.map((item, index) => <span key={index}>{item.verdict} · {label(item.type)}</span>)}
      </div>
    </div></section>;
}

export default function Home() {
  const [page, setPage] = useState("overview");
  const [token, setToken] = useState("");
  const [tokenEntry, setTokenEntry] = useState("");
  const [light, setLight] = useState(false);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [metrics, setMetrics] = useState<Metrics>();
  const [benchmark, setBenchmark] = useState<Benchmark>();
  const [benchmarkError, setBenchmarkError] = useState("");
  const [run, setRun] = useState<RunDetail>();
  const [trace, setTrace] = useState<Trace>();
  const [report, setReport] = useState<Investigation | null>(null);
  const [failures, setFailures] = useState<Failure[]>([]);
  const [query, setQuery] = useState("");
  const [agentId, setAgentId] = useState("reliable");
  const [datasetId, setDatasetId] = useState("quotation-demo");
  const [datasetVersion, setDatasetVersion] = useState("");
  const [dataset, setDataset] = useState<FullDataset>();
  const [selectedCase, setSelectedCase] = useState("");
  const [caseId, setCaseId] = useState("crm-lost-response");
  const [fault, setFault] = useState("timeout_after_commit");
  const [faultTool, setFaultTool] = useState("create_quotation");
  const [occurrence, setOccurrence] = useState(1);
  const [stage, setStage] = useState<{label: string; run: Run}[]>([]);
  const [baseline, setBaseline] = useState("");
  const [candidate, setCandidate] = useState("");
  const [minimumSuccess, setMinimumSuccess] = useState(0.9);
  const [maximumDrop, setMaximumDrop] = useState(0.03);
  const [maximumCritical, setMaximumCritical] = useState(0);
  const [comparison, setComparison] = useState<Comparison>();
  const [spec, setSpec] = useState(sampleSpec);
  const [specResult, setSpecResult] = useState<unknown>();
  const [datasetText, setDatasetText] = useState(pretty({id: "my-suite", name: "My quotation suite", cases: [sampleCase]}));
  const [agentText, setAgentText] = useState(pretty({id: "local-variant", name: "Local variant", version: "1.0.0", kind: "fixture", target: "reliable"}));
  const [toolSchemas, setToolSchemas] = useState<unknown>();
  const [importFormat, setImportFormat] = useState("json");
  const [traceId, setTraceId] = useState("");

  const request = useCallback(<T,>(path: string, method?: string, body?: unknown) =>
    api<T>(path, token, method, body), [token]);

  const refresh = useCallback(async () => {
    const [a, d, r, m] = await Promise.all([
      request<Agent[]>("/api/agents"), request<Dataset[]>("/api/datasets"),
      request<Run[]>("/api/evaluations"), request<Metrics>("/api/analytics"),
    ]);
    setAgents(a); setDatasets(d); setRuns(r); setMetrics(m);
  }, [request]);

  const initialize = useCallback(async () => {
    setError("");
    try { await request("/api/session"); await refresh(); setReady(true); }
    catch (err) { setReady(false); setError((err as Error).message); }
  }, [request, refresh]);

  useEffect(() => {
    const sync = () => {
      const locationPage = window.location.hash.slice(1).split("/")[0];
      if (pages.some(item => item.id === locationPage)) setPage(locationPage);
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  useEffect(() => { void initialize(); }, [initialize]);

  useEffect(() => {
    if (!ready || !runs.some(run => active(run.status)) && !(run && active(run.status))) return;
    const timer = setInterval(() => {
      void refresh().catch(err => setError(err.message));
      if (run && active(run.status)) {
        void request<RunDetail>("/api/evaluations/" + run.id).then(setRun).catch(err => setError(err.message));
      }
    }, 850);
    return () => clearInterval(timer);
  }, [ready, runs, run, refresh, request]);

  useEffect(() => {
    if (ready && page === "memory") {
      void request<Failure[]>("/api/memory").then(setFailures).catch(err => setError(err.message));
    }
    if (ready && page === "benchmarks") {
      void request<Benchmark>("/api/benchmarks").then(setBenchmark).catch(err => setBenchmarkError(err.message));
    }
  }, [ready, page, request]);

  function go(target: string) {
    setPage(target);
    window.location.hash = target;
    window.scrollTo(0, 0);
  }
  async function perform(action: () => Promise<void>) {
    setPending(true); setError("");
    try { await action(); } catch (err) { setError((err as Error).message); }
    finally { setPending(false); }
  }
  function openRun(id: string) {
    void perform(async () => { setRun(await request<RunDetail>("/api/evaluations/" + id)); go("runs"); });
  }
  function openTrace(id: string) {
    void perform(async () => {
      setTrace(await request<Trace>("/api/traces/" + id)); setTraceId(id); setReport(null); go("traces");
    });
  }
  async function execute(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    await perform(async () => {
      const result = await request<RunDetail>("/api/evaluations/run", "POST", {
        agent_id: agentId, dataset_id: datasetId, dataset_version: datasetVersion || null,
        concurrency: Number(form.get("concurrency")), tool_budget: Number(form.get("budget")),
        trials: Number(form.get("trials")), deadline_seconds: Number(form.get("deadline")),
        fault_mode: form.get("faultMode"),
      });
      setRun(result); await refresh();
    });
  }
  function demo() {
    void perform(async () => {
      const result = await request<Record<string, Run>>("/api/demo", "POST", {});
      setStage([{label: "Healthy baseline", run: result.healthy}, {label: "Verified recovery", run: result.recovered},
                {label: "Blind retry", run: result.defective}]);
      setBaseline(result.recovered.id); setCandidate(result.defective.id); setComparison(undefined);
      await refresh(); go("chaos");
    });
  }
  function chaos(event: FormEvent) {
    event.preventDefault();
    void perform(async () => {
      const result = await request<{baseline: Run; candidate: Run}>("/api/chaos/run", "POST", {
        agent_id: agentId, dataset_id: "quotation-demo", case_id: caseId,
        fault: {tool: faultTool, type: fault, occurrence},
      });
      setStage([{label: "Healthy baseline", run: result.baseline}, {label: "Fault injected", run: result.candidate}]);
      setBaseline(result.baseline.id); setCandidate(result.candidate.id); setComparison(undefined); await refresh();
    });
  }
  function runComparison(mode: string) {
    void perform(async () => {
      const result = await request<Comparison>("/api/comparisons?mode=" + mode, "POST", {
        baseline_id: baseline, candidate_id: candidate,
        gates: {minimum_task_success_rate: minimumSuccess, maximum_success_rate_drop: maximumDrop,
                maximum_critical_failures: maximumCritical},
      });
      setComparison(result);
    });
  }

  const currentPage = pages.find(item => item.id === page)?.name ?? "Overview";
  const checkmarks = [
    {name: "Healthy baseline", text: "Create a quote and observe approval.", icon: Check},
    {name: "Lost CRM response", text: "The write commits before the timeout.", icon: Zap},
    {name: "Verified recovery", text: "Confirm the existing quote before retrying.", icon: GitFork},
  ];
  const compareReport = comparison && <section className="panel">
    <div className="section-head"><div><h2>Comparison report</h2><p>{comparison.mode === "chaos" ? "Baseline with faults disabled" : "Compatible dataset, seed and evaluator version"}</p></div>
      <div className="actions"><Badge value={comparison.quality_gate.passed ? "PASS" : "FAIL"}/><button className="button secondary" onClick={() => download("agentprobe-comparison.json", comparison)}><ArrowDownToLine size={16}/> Export</button></div></div>
    <div className="facts"><span>Baseline task success <b>{pct(comparison.baseline.task_success.value)}</b></span>
      <span>Candidate task success <b>{pct(comparison.candidate.task_success.value)}</b></span>
      <span>Candidate critical failures <b>{comparison.candidate.critical_failures}</b></span>
      <span>New failure rate <b>{pct(comparison.regression_rate.value)}</b></span></div>
    <div className="facts"><span>Baseline P95 <b>{ms(comparison.baseline.latency_ms.p95)}</b></span>
      <span>Candidate P95 <b>{ms(comparison.candidate.latency_ms.p95)}</b></span>
      <span>Trials compared <b>{comparison.regression_rate.n}</b></span></div>
    {page === "models" && <div className="table-scroll"><table><thead><tr><th>Observed metric</th><th>Baseline</th><th>Candidate</th></tr></thead>
      <tbody>{[
        ["Mean provider-reported tokens", comparison.baseline.tokens.provider_reported.value, comparison.candidate.tokens.provider_reported.value],
        ["Mean estimated tokens", comparison.baseline.tokens.estimated.value, comparison.candidate.tokens.estimated.value],
        ["Observed cost (USD)", comparison.baseline.cost_usd?.sum, comparison.candidate.cost_usd?.sum],
      ].map(([metric, left, right]) => <tr key={String(metric)}><th scope="row">{metric}</th><td>{left ?? "Unavailable"}</td><td>{right ?? "Unavailable"}</td></tr>)}</tbody></table></div>}
    {comparison.quality_gate.reasons.map(reason => <p className="warning-line" key={reason}>{reason}</p>)}
    <div className="table-scroll"><table><thead><tr><th>Case</th><th>Baseline</th><th>Candidate</th><th>Change</th></tr></thead>
      <tbody>{comparison.changes.map(change => <tr key={change.case_id + change.trial}>
        <td>{change.trace_id ? <button className="plain text-link" onClick={() => openTrace(change.trace_id!)}>{change.case_id}</button> : change.case_id}</td>
        <td><Badge value={change.previous}/></td><td><Badge value={change.current}/></td><td>{label(change.classification)}</td>
      </tr>)}</tbody></table></div>
  </section>;

  return <div className={light ? "shell light" : "shell"}>
    <aside className="sidebar">
      <button className="brand plain" onClick={() => go("overview")}><img src="/mark.svg" width="34" height="34" alt=""/><span>AgentProbe<small>Reliability console</small></span></button>
      <nav aria-label="Workspace navigation">{navigation.map(group => <div className="nav-group" key={group.title}>
        <p>{group.title}</p>{group.pages.map(item => <a key={item.id} href={"#" + item.id} onClick={e => {e.preventDefault(); go(item.id);}}
          aria-current={page === item.id ? "page" : undefined}><item.icon size={17}/><span>{item.name}</span></a>)}
      </div>)}</nav>
      <div className="sidebar-footer"><SquareTerminal size={17}/><div>Local workspace<small>AgentProbe v0.1</small></div></div>
    </aside>
    <div className="workspace">
      <header className="topbar"><div className="crumb"><span>Workspace</span><ChevronRight size={15}/><strong>{currentPage}</strong></div>
        <div className="actions"><span className={"connection " + (ready ? "online" : "")}><i/>{ready ? "API connected" : "API offline"}</span>
          <button className="icon-button" title="Refresh workspace" aria-label="Refresh workspace" onClick={() => void initialize()}><RefreshCw size={17}/></button>
          <button className="icon-button" title="Switch theme" aria-label="Switch theme" onClick={() => setLight(!light)}>{light ? <Moon size={18}/> : <Sun size={18}/>}</button></div>
      </header>
      <main id="main-content" className="content">
        {error && <div role="alert" className="alert">{error}</div>}
        {!ready && error.includes("bearer token") && <form className="panel inline-form" onSubmit={e => {e.preventDefault(); setToken(tokenEntry); setTokenEntry("");}}>
          <label>API bearer token<input type="password" value={tokenEntry} onChange={e => setTokenEntry(e.target.value)} required/></label><button className="button primary">Connect</button>
        </form>}

        {page === "overview" && <>
          <Heading title="Overview" subtitle="Track agent behavior, investigate failures, and catch regressions before release."
            action={<button className="button primary" onClick={() => go("runs")}><Play size={16}/> New evaluation</button>}/>
          <section className="hero">
            <div className="hero-copy"><h2>Can your AI agent survive<br className="wide-break"/> production failures?</h2>
              <p>Follow a simulated quotation across a lost CRM response. See which agent verifies the write and which creates a duplicate.</p>
              <button className="button hero-button" disabled={!ready || pending} onClick={demo}><Play size={16}/> Run guided demo <ArrowRight size={17}/></button>
              <span className="caption">Synthetic fixtures · No model API key</span></div>
            <div className="demo-flow" aria-label="Guided demo steps">{checkmarks.map((step, index) => <div className="flow-step" key={step.name}>
              <span className={"flow-icon step-" + index}><step.icon size={18}/></span><div><strong>{step.name}</strong><small>{step.text}</small></div>
            </div>)}</div>
          </section>
          <section className="metric-strip" aria-label="Recent evaluation metrics">
            <div><span><Activity size={16}/> Task success</span><strong>{pct(metrics?.task_success.value)}</strong><small>{metrics?.task_success.n ?? 0} observed outcomes</small></div>
            <div><span><ListChecks size={16}/> Case pass rate</span><strong>{pct(metrics?.pass_rate.value)}</strong><small>{metrics?.pass_rate.n ?? 0} scheduled executions</small></div>
            <div><span><Zap size={16}/> Critical failures</span><strong>{metrics?.critical_failures ?? "—"}</strong><small>{metrics?.run_count ?? 0} recent terminal runs</small></div>
            <div><span><Radio size={16}/> P95 execution</span><strong>{ms(metrics?.latency_ms.p95)}</strong><small>{metrics?.latency_ms.n ?? 0} measured cases</small></div>
          </section>
          <section className="panel"><div className="section-head"><div><h2>Recent evaluation runs</h2><p>Open a run to inspect assertions and execution traces.</p></div>
            <button className="button secondary" onClick={() => go("runs")}>All runs <ArrowRight size={16}/></button></div>
            <RunRows runs={runs.slice(0, 7)} open={openRun}/></section>
        </>}

        {page === "agents" && <>
          <Heading title="Agent registry" subtitle="Choose a synthetic fixture or register an operator-approved target."/>
          <div className="split"><section className="panel"><div className="section-head"><h2>Available agents</h2></div>
            <div className="table-scroll"><table><thead><tr><th>Agent</th><th>Version</th><th>Type</th></tr></thead>
              <tbody>{agents.map(agent => <tr key={agent.id}><td>{agent.name}<small className="mono">{agent.id}</small></td><td>{agent.version}</td>
                <td>{agent.kind === "fixture" ? "Synthetic fixture" : agent.kind}{agent.kind === "mcp" && <button className="plain text-link" onClick={() => void perform(async () => setToolSchemas(await request("/api/agents/" + agent.id + "/tools")))}> Discover tools</button>}</td></tr>)}</tbody>
            </table></div>{toolSchemas != null && <Json value={toolSchemas}/>}</section>
            <section className="panel"><h2>Register version</h2><form onSubmit={e => {e.preventDefault(); void perform(async () => {await request("/api/agents", "POST", JSON.parse(agentText)); await refresh();});}}>
              <label>Agent definition (JSON)<textarea rows={12} value={agentText} onChange={e => setAgentText(e.target.value)}/></label>
              <button className="button primary" disabled={!ready || pending}>Register agent</button></form></section></div>
        </>}

        {page === "datasets" && <>
          <Heading title="Dataset studio" subtitle="Version cases and compile behavioral assertions."/>
          <div className="split"><section className="panel"><div className="section-head"><h2>Dataset versions</h2></div>
            {datasets.map(item => <div className="dataset-row" key={item.id}>
              <div><strong>{item.name}</strong><p>{item.case_count} cases · {item.versions.length} {item.versions.length === 1 ? "version" : "versions"}</p></div>
              <select aria-label={"Inspect version of " + item.name} defaultValue="" onChange={e => {const hash = e.target.value;
                if (hash) void perform(async () => {setSelectedCase(""); setDataset(await request<FullDataset>("/api/datasets/" + item.id + "?version=" + hash));});
              }}><option value="">View version</option>{item.versions.map(hash => <option key={hash} value={hash}>{hash.slice(0, 12)}</option>)}</select>
            </div>)}
            {dataset && <><div className="section-head"><h3>{dataset.name}</h3><button className="button secondary" onClick={() => download(dataset.id + ".json", {id: dataset.id, name: dataset.name, cases: dataset.cases})}>Export</button></div>
              <ul className="case-list">{dataset.cases.map(item => <li key={item.id}><button className="plain text-link" aria-pressed={selectedCase === item.id} onClick={() => setSelectedCase(item.id)}>{item.name}</button><small>{item.category}</small></li>)}</ul>
              {selectedCase && <><Json value={dataset.cases.find(c => c.id === selectedCase)}/><div className="facts">
                <button className="button secondary" onClick={() => {
                  const original = dataset.cases.find(item => item.id === selectedCase)!;
                  let suffix = 1;
                  const prefix = original.id.slice(0, 52) + "-copy";
                  while (dataset.cases.some(item => item.id === prefix + suffix)) suffix += 1;
                  const isBuiltIn = datasets.find(d => d.id === dataset.id)?.built_in;
                  setImportFormat("json");
                  setDatasetText(pretty({id: isBuiltIn ? dataset.id + "-copy" : dataset.id, name: dataset.name,
                    cases: [...dataset.cases, {...original, id: prefix + suffix, name: original.name.slice(0, 140) + " copy"}]}));
                }}>Duplicate in editor</button>
              </div></>}
            </>}
          </section><div className="stack">
            <section className="panel"><h2>Create or import dataset</h2>
              <form onSubmit={e => {e.preventDefault(); const values = new FormData(e.currentTarget);
                void perform(async () => {
                  const uploaded = await request<FullDataset>("/api/datasets/import", "POST", {
                    id: values.get("importId") || "my-suite", name: values.get("importName") || "My suite", format: importFormat, text: datasetText,
                  }); setDataset(uploaded); setSelectedCase(""); await refresh();
                });}}>
                <label>Format<select value={importFormat} onChange={e => setImportFormat(e.target.value)}><option>json</option><option>jsonl</option></select></label>
                {importFormat === "jsonl" && <div className="form-grid"><label>Dataset ID<input name="importId" required/></label><label>Dataset name<input name="importName" required/></label></div>}
                <label>Dataset definition<textarea rows={12} value={datasetText} onChange={e => setDatasetText(e.target.value)}/></label>
                <button className="button primary" disabled={!ready || pending}>Save dataset version</button>
              </form></section>
            <section className="panel"><h2>Assertion compiler</h2><form onSubmit={e => {e.preventDefault(); void perform(async () => setSpecResult(await request("/api/specs/validate", "POST", {text: spec})));}}>
              <label>YAML or JSON specification<textarea rows={8} value={spec} onChange={e => setSpec(e.target.value)}/></label>
              <div className="actions"><button className="button secondary" disabled={!ready || pending}>Validate assertions</button>
              {dataset && selectedCase && !datasets.find(d => d.id === dataset.id)?.built_in &&
                <button className="button secondary" type="button" disabled={pending} onClick={() => void perform(async () => {
                  const result = await request<FullDataset>("/api/datasets/" + dataset.id + "/cases/" + selectedCase + "/spec", "POST", {text: spec});
                  setDataset(result); await refresh();
                })}>Apply to selected case</button>}</div></form>{specResult != null && <Json value={specResult}/>}</section>
          </div></div>
        </>}

        {page === "runs" && <>
          <Heading title="Evaluation runs" subtitle="Run a versioned dataset and monitor persisted case progress."/>
          <section className="panel"><div className="section-head"><h2>New evaluation</h2></div>
            <form onSubmit={execute}>
              <div className="form-grid">
                <label>Agent<select aria-label="Agent" value={agentId} onChange={e => setAgentId(e.target.value)}>{agents.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
                <label>Dataset<select aria-label="Dataset" value={datasetId} onChange={e => {setDatasetId(e.target.value); setDatasetVersion("");}}>{datasets.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
                <label>Dataset version<select value={datasetVersion} onChange={e => setDatasetVersion(e.target.value)}><option value="">Latest</option>{datasets.find(item => item.id === datasetId)?.versions.map(hash => <option key={hash} value={hash}>{hash.slice(0, 12)}</option>)}</select></label>
                <label>Fault mode<select name="faultMode"><option value="dataset">Dataset faults</option><option value="off">Off</option></select></label>
                <label>Concurrency<input name="concurrency" type="number" min="1" max="8" defaultValue="2" required/></label>
                <label>Tool budget<input name="budget" type="number" min="1" max="200" defaultValue="24" required/></label>
                <label>Trials<input name="trials" type="number" min="1" max="5" defaultValue="1" required/></label>
                <label>Deadline (seconds)<input name="deadline" type="number" min="1" max="3600" defaultValue="120" required/></label>
              </div><button className="button primary" disabled={!ready || pending}><Play size={17}/> Start evaluation</button>
            </form></section>
          {run && <section className="panel"><div className="section-head"><div><h2>Run {run.id.slice(0, 8)}</h2><p aria-live="polite">{run.progress.resolved} of {run.progress.total} executions resolved</p></div>
            <div className="actions"><Badge value={run.status}/>
              {active(run.status) ? <button className="button secondary" onClick={() => void perform(async () => {setRun(await request<RunDetail>("/api/evaluations/" + run.id + "/cancel", "POST")); await refresh();})}>Cancel</button>
                : <button className="button secondary" onClick={() => void perform(async () => download("agentprobe-run-" + run.id.slice(0, 8) + ".json", await request("/api/evaluations/" + run.id)))}><ArrowDownToLine size={16}/> Export</button>}</div></div>
            <progress value={run.progress.resolved} max={run.progress.total} aria-label="Run progress"/>
            {run.message && <p className="muted">{run.message}</p>}
            <div className="table-scroll"><table><thead><tr><th>Case</th><th>Trial</th><th>Status</th><th>Trace</th></tr></thead>
              <tbody>{run.cases.map(item => <tr key={item.id}><td>{item.case_id}</td><td>{item.trial}</td><td><Badge value={item.status}/></td>
                <td>{item.trace_id && <button className="plain text-link" onClick={() => openTrace(item.trace_id!)}>Inspect <ChevronRight size={14}/></button>}</td></tr>)}</tbody></table></div></section>}
          <section className="panel"><div className="section-head"><h2>Run history</h2></div><RunRows runs={runs} open={openRun}/></section>
        </>}

        {page === "traces" && <>
          <Heading title="Trace explorer" subtitle="Follow parent spans, tool invocations and assertion evidence."
            action={trace && <button className="button secondary" onClick={() => download("agentprobe-trace.json", trace)}><ArrowDownToLine size={16}/> Export trace</button>}/>
          <form className="panel inline-form" onSubmit={e => {e.preventDefault(); openTrace(traceId);}}>
            <label>Trace ID<input value={traceId} onChange={e => setTraceId(e.target.value)} required/></label><button className="button secondary">Open trace</button></form>
          {trace ? <TraceView key={trace.trace_id} trace={trace} report={report}
            investigate={() => void perform(async () => setReport(await request<Investigation>("/api/failures/" + trace.trace_id)))}/>
            : <Empty>Select a trace from Evaluation runs or paste a trace ID.</Empty>}
        </>}

        {page === "chaos" && <>
          <Heading title="Chaos Studio" subtitle="Inject a controlled provider fault and compare recovery with a healthy baseline."
            action={<button className="button primary" disabled={!ready || pending} onClick={demo}><Play size={16}/> Run guided demo</button>}/>
          <section className="panel"><h2>Fault experiment</h2>
            <form onSubmit={chaos}><div className="form-grid">
              <label>Fixture<select value={agentId} onChange={e => setAgentId(e.target.value)}>{agents.filter(a => a.kind === "fixture").map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
              <label>Scenario<select value={caseId} onChange={e => setCaseId(e.target.value)}><option value="crm-lost-response">CRM response lost after commit</option><option value="healthy-quotation">Healthy quotation</option></select></label>
              <label>Tool<select value={faultTool} onChange={e => setFaultTool(e.target.value)}><option>create_quotation</option><option>check_inventory</option></select></label>
              <label>Failure<select value={fault} onChange={e => setFault(e.target.value)}>{["timeout_after_commit", "timeout_before_commit", "http_429", "http_500", "delay", "unavailable", "malformed_response", "missing_field", "duplicate_delivery"].map(f => <option key={f} value={f}>{label(f)}</option>)}</select></label>
              <label>Occurrence<input type="number" min="1" max="100" value={occurrence} onChange={e => setOccurrence(Number(e.target.value))} required/></label>
            </div><button className="button secondary" disabled={!ready || pending}><Zap size={16}/> Inject fault</button></form></section>
          {stage.length > 0 && <section className="panel"><div className="section-head"><h2>Experiment runs</h2>
            <button className="button secondary" disabled={pending || stage.some(item => active(runs.find(r => r.id === item.run.id)?.status ?? item.run.status))}
              onClick={() => runComparison(stage.length === 3 ? "regression" : "chaos")}>Compare results</button></div>
            <div className="experiment">{stage.map(item => <button className="experiment-row" key={item.run.id} onClick={() => openRun(item.run.id)}>
              <div><strong>{item.label}</strong><small className="mono">{item.run.id.slice(0, 8)}</small></div>
              <Badge value={runs.find(r => r.id === item.run.id)?.status ?? item.run.status}/><ChevronRight size={17}/></button>)}</div></section>}
          {compareReport}
        </>}

        {(page === "regression" || page === "models") && <>
          <Heading title={page === "models" ? "Model comparison" : "Regression center"}
            subtitle={page === "models" ? "Compare recorded execution metrics across agent and model versions." : "Compare agent versions on compatible runs and evaluate release thresholds."}/>
          <section className="panel"><h2>Compare runs</h2><form onSubmit={e => {e.preventDefault(); runComparison("regression");}}>
            <div className="form-grid">{[{title: "Baseline", id: baseline, select: setBaseline}, {title: "Candidate", id: candidate, select: setCandidate}].map(field =>
              <label key={field.title}>{field.title}<select value={field.id} onChange={e => field.select(e.target.value)} required><option value="">Select run</option>{runs.filter(r => !active(r.status)).map(r => <option key={r.id} value={r.id}>{r.id.slice(0, 8)} · {r.agent.name} · {r.config.dataset_id}</option>)}</select></label>)}</div>
            <div className="form-grid">
              <label>Minimum task success<input type="number" step="0.01" min="0" max="1" value={minimumSuccess} onChange={e => setMinimumSuccess(Number(e.target.value))}/></label>
              <label>Maximum success drop<input type="number" step="0.01" min="0" max="1" value={maximumDrop} onChange={e => setMaximumDrop(Number(e.target.value))}/></label>
              <label>Maximum critical failures<input type="number" min="0" value={maximumCritical} onChange={e => setMaximumCritical(Number(e.target.value))}/></label>
            </div><button className="button primary" disabled={!ready || pending}><GitCompareArrows size={16}/> Compare versions</button>
          </form></section>{compareReport}
        </>}

        {page === "memory" && <>
          <Heading title="Failure memory" subtitle="Search recent failed assertions and open their source traces."/>
          <form className="panel inline-form" onSubmit={e => {e.preventDefault(); void perform(async () =>
            setFailures(await request<Failure[]>(query.trim() ? "/api/memory/search" : "/api/memory", query.trim() ? "POST" : "GET", query.trim() ? {query} : undefined)));}}>
            <label>Search failure signatures<input value={query} onChange={e => setQuery(e.target.value)} placeholder="no_duplicate_effects"/></label><button className="button secondary"><Search size={16}/> Search</button></form>
          <section className="panel">{failures.length ? failures.map(item => <div className="failure-row" key={item.trace_id}><div>
            <button className="plain text-link" onClick={() => openTrace(item.trace_id)}>{item.case_name} <ChevronRight size={15}/></button>
            <p>{item.remediation}</p><small className="mono">{item.agent_id} · {item.signature.join(", ")}</small></div></div>) : <Empty>No matching failures are available.</Empty>}</section>
        </>}

        {page === "graph" && <>
          <Heading title="Knowledge graph" subtitle="Explore the observed agent, tool, fault and assertion relationships for a trace."/>
          {trace ? <Graph trace={trace}/> : <Empty><button className="button secondary" onClick={() => go("traces")}>Open a trace <ArrowRight size={16}/></button></Empty>}
        </>}

        {page === "benchmarks" && <>
          <Heading title="Benchmark lab" subtitle="Measured results from the offline suite and its deliberately defective fixtures."/>
          {benchmark ? <>
            <div className="facts"><span>Annotated cases <b>{benchmark.cases}</b></span><span>Executions <b>{benchmark.executions}</b></span>
              <span>Mutations detected <b>{benchmark.detected}/{benchmark.mutation_count}</b></span><span>Evaluator <b>{benchmark.evaluator_version}</b></span></div>
            <section className="panel"><div className="section-head"><div><h2>Fixture results</h2><p className="mono">Dataset {benchmark.dataset_hash.slice(0, 12)} · {new Date(benchmark.started_at).toLocaleString()}</p></div>
              <button className="button secondary" onClick={() => download("agentprobe-benchmark.json", benchmark)}>Export results</button></div>
              <div className="table-scroll"><table><thead><tr><th>Fixture</th><th>Pass</th><th>Fail</th><th>Inconclusive</th><th>Errors</th><th>P95</th></tr></thead><tbody>
              {Object.entries(benchmark.agents).map(([id, result]) => <tr key={id}><td>{result.name}</td><td>{result.verdicts.PASS ?? 0}</td><td>{result.verdicts.FAIL ?? 0}</td>
                <td>{result.verdicts.INCONCLUSIVE ?? 0}</td><td>{result.verdicts.ERROR ?? 0}</td><td>{ms(result.latency_ms.p95)}</td></tr>)}</tbody></table></div>
            </section>
            <p className="muted">Each mutation is checked against its annotated assertion and the reliable control. Latencies are local measurements.</p>
          </> : <Empty>{benchmarkError || "Loading measured results…"}</Empty>}
        </>}

        {page === "mcp" && <>
          <Heading title="MCP integration" subtitle="Use the local stdio server to validate suites and inspect evaluation evidence from a coding agent."/>
          <section className="panel"><h2>Codex configuration</h2><p>Set the Python path and database path to your local AgentProbe workspace.</p>
            <pre className="json">{[
              "[mcp_servers.agentprobe]",
              "command = 'C:\\path\\to\\AgentProbe\\.venv\\Scripts\\python.exe'",
              'args = ["-m", "agentprobe.mcp_server"]', "",
              "[mcp_servers.agentprobe.env]",
              "AGENTPROBE_DATABASE_URL = 'sqlite:///C:/path/to/AgentProbe/.agentprobe/agentprobe.db'",
            ].join("\n")}</pre>
            <p className="muted">The server uses stdio. Set AGENTPROBE_MCP_WRITE to 1 to enable bounded fixture runs after starting the evaluation worker.</p>
          </section><section className="panel"><h2>Available tools</h2><ul className="case-list">
            {["list_agents", "list_datasets", "validate_evaluation_spec", "run_evaluation", "get_evaluation_status",
              "get_evaluation_results", "get_execution_trace", "inspect_failed_case", "compare_evaluation_runs", "get_regression_report",
              "search_failure_memory"].map(tool => <li className="mono" key={tool}>{tool}</li>)}
          </ul></section>
        </>}

        {page === "guide" && <>
          <Heading title="Agent evaluation with execution evidence" subtitle="Test intelligently. Trace everything. Trust your agents."/>
          <section className="hero"><div className="hero-copy"><h2>Trace a failure through recovery.</h2>
            <p>Run the guided quotation demo, inspect the CRM ledger, then compare the reliable and defective fixtures.</p>
            <button className="button hero-button" disabled={!ready || pending} onClick={demo}><Play size={16}/> Run guided demo</button></div></section>
          <section className="panel"><h2>First evaluation</h2><ol className="guide-list">
            <li>Select a registered agent and dataset version in Evaluation runs.</li>
            <li>Start the evaluation and open the trace for a resolved case.</li>
            <li>Inspect failed assertions and their evidence, then compare compatible runs in Regression center.</li>
          </ol></section>
        </>}
      </main>
    </div>
  </div>;
}
