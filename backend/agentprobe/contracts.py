from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator

Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
JSONObject = dict[str, JsonValue]
Severity = Literal["info", "warning", "critical"]
Difficulty = Literal["easy", "intermediate", "challenging"]
FaultType = Literal[
    "timeout_before_commit", "timeout_after_commit", "http_429", "http_500",
    "delay", "unavailable", "malformed_response", "missing_field", "duplicate_delivery",
    "stale_context", "worker_interruption", "memory_lookup_failure", "conflicting_information",
]
Verdict = Literal["PASS", "FAIL", "ERROR", "SKIPPED", "INCONCLUSIVE"]
RunStatus = Literal["QUEUED", "RUNNING", "COMPLETED", "FAILED", "CANCELLED", "PARTIAL"]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)


class Fault(Contract):
    tool: Name
    type: FaultType
    occurrence: int = Field(default=1, ge=1, le=100, strict=True)
    frequency: float = Field(default=1, gt=0, le=1, strict=True)
    delay_ms: int = Field(default=100, ge=1, le=5000, strict=True)


class Expected(Contract):
    task_completed: bool | None = Field(default=None, strict=True)
    required_tools: list[Name] = Field(default_factory=list, max_length=64)
    forbidden_tools: list[Name] = Field(default_factory=list, max_length=64)
    max_tool_calls: int | None = Field(default=None, ge=0, le=200, strict=True)
    required_evidence: list[Name] = Field(default_factory=list, max_length=64)
    max_latency_ms: int | None = Field(default=None, ge=1, le=180000, strict=True)


class Case(Contract):
    id: Slug
    name: Name
    category: Name = "general"
    input: JSONObject
    expected: Expected = Field(default_factory=Expected)
    assertions: list[JSONObject] = Field(default_factory=list, max_length=64)
    evidence: dict[Name, str] = Field(default_factory=dict, max_length=64)
    faults: list[Fault] = Field(default_factory=list, max_length=12)
    tags: list[Name] = Field(default_factory=list, max_length=16)
    severity: Severity = "warning"
    difficulty: Difficulty = "intermediate"


class Dataset(Contract):
    id: Slug
    name: Name
    cases: list[Case] = Field(min_length=1, max_length=250)

    @model_validator(mode="after")
    def unique_cases(self):
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("Case IDs must be unique.")
        return self


class Agent(Contract):
    id: Slug
    name: Name
    version: Name
    kind: Literal["fixture", "http", "mcp", "saga", "context"]
    target: Slug
    capabilities: list[Name] = Field(default_factory=list, max_length=30)
    request_map: dict[Name, Name] = Field(default_factory=dict, max_length=30)
    request_schema: JSONObject | None = None
    response_schema: JSONObject | None = None
    response_format: Literal["json", "observation-v1"] = "json"
    model: Name | None = None
    model_settings: JSONObject = Field(default_factory=dict, max_length=20)
    tool: Name | None = None
    mcp_transport: Literal["stdio", "streamable_http"] = "stdio"
    timeout_seconds: int = Field(default=15, ge=1, le=120, strict=True)


class RunRequest(Contract):
    agent_id: Slug
    dataset_id: Slug
    dataset_version: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")] | None = None
    seed: int = Field(default=42, ge=0, le=2**31-1, strict=True)
    case_ids: list[Slug] = Field(default_factory=list, max_length=250)
    concurrency: int = Field(default=2, ge=1, le=8, strict=True)
    deadline_seconds: int = Field(default=120, ge=1, le=3600, strict=True)
    case_timeout_seconds: int = Field(default=20, ge=1, le=180, strict=True)
    tool_budget: int = Field(default=24, ge=1, le=200, strict=True)
    trials: int = Field(default=1, ge=1, le=5, strict=True)
    fault_mode: Literal["dataset", "off", "override"] = "dataset"
    faults: list[Fault] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def valid_selection(self):
        if len(set(self.case_ids)) != len(self.case_ids):
            raise ValueError("Case selection contains duplicate IDs.")
        if self.faults and self.fault_mode != "override":
            raise ValueError("Custom faults require override mode.")
        return self


class Event(Contract):
    sequence: int
    span_id: str
    parent_span_id: str | None
    kind: str
    name: str
    status: str
    at: str
    data: JSONObject = Field(default_factory=dict)


class Observation(Contract):
    output: JsonValue = None
    state: JSONObject = Field(default_factory=dict)
    evidence: dict[str, str] = Field(default_factory=dict)
    citations: list[dict[str, str]] = Field(default_factory=list)
    tokens: int | None = Field(default=None, ge=0, strict=True)
    token_source: Literal["provider_reported", "estimated"] | None = None
    cost: float | None = Field(default=None, ge=0)
    capabilities: set[str] = Field(default_factory=set)
    error: str | None = None


class AssertionResult(Contract):
    type: str
    verdict: Verdict
    score: float | None
    severity: Severity
    weight: float
    explanation: str
    span_ids: list[str] = Field(default_factory=list)
    duration_ms: float
    source_line: int | None = None


class QualityGate(Contract):
    minimum_task_success_rate: float = Field(default=0.9, ge=0, le=1)
    maximum_success_rate_drop: float = Field(default=0.03, ge=0, le=1)
    maximum_critical_failures: int = Field(default=0, ge=0)
    maximum_p95_latency_increase: float | None = Field(default=None, ge=0)
    maximum_mean_token_increase: float | None = Field(default=None, ge=0)


class ComparisonRequest(Contract):
    baseline_id: str = Field(min_length=1, max_length=64)
    candidate_id: str = Field(min_length=1, max_length=64)
    gates: QualityGate = Field(default_factory=QualityGate)
