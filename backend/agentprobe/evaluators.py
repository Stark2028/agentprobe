from dataclasses import dataclass
from time import perf_counter
from typing import Callable

from jsonschema import Draft202012Validator

from .contracts import AssertionResult, Case, Event, Observation
from .dsl import Assertion
from .util import path_value

MISSING = object()
RULES: dict[str, tuple[str | None, Callable]] = {}


@dataclass
class Context:
    case: Case
    observation: Observation
    events: list[Event]
    latency: float

    def events_of(self, kind, name=None):
        return [e for e in self.events if e.kind == kind and (name is None or e.name == name)]


def rule(kind, capability=None):
    def register(fn):
        RULES[kind] = (capability, fn)
        return fn
    return register


def answer(passed, explanation, events=()):
    return passed, explanation, [e.span_id for e in events][:16]


def equals(actual, expected):
    if type(actual) is not type(expected):
        return False
    if isinstance(actual, dict):
        return actual.keys() == expected.keys() and all(equals(v, expected[k]) for k, v in actual.items())
    if isinstance(actual, list):
        return len(actual) == len(expected) and all(equals(a, b) for a, b in zip(actual, expected))
    return actual == expected


def subsequence(sequence, actual):
    remaining = iter(actual)
    return all(any(item == expected for item in remaining) for expected in sequence)


@rule("exact_match", "output")
def exact(ctx, value, path=None):
    actual = path_value(ctx.observation.output, path, MISSING) if path else ctx.observation.output
    return answer(equals(actual, value), "Output value must equal the configured JSON value.")


@rule("normalized_text", "output")
def normalized(ctx, value, path=None):
    actual = path_value(ctx.observation.output, path, MISSING) if path else ctx.observation.output

    def normalize(text):
        return " ".join(text.casefold().split())

    return answer(isinstance(actual, str) and normalize(actual) == normalize(value),
                  "Compare text after whitespace and case normalization.")


@rule("numeric_tolerance", "output")
def numeric(ctx, value, tolerance, path=None):
    actual = path_value(ctx.observation.output, path, MISSING) if path else ctx.observation.output
    return answer(type(actual) in (float, int) and abs(actual - value) <= tolerance,
                  "Output must be within the configured numeric tolerance.")


@rule("json_schema", "output")
def schema(ctx, schema):
    error = next(Draft202012Validator(schema).iter_errors(ctx.observation.output), None)
    message = "Output conforms to JSON Schema." if error is None else f"Schema violation at {list(error.path)}."
    return answer(error is None, message)


@rule("required_fields", "output")
def required_fields(ctx, fields):
    missing = [field for field in fields if path_value(ctx.observation.output, field, MISSING) is MISSING]
    return answer(not missing, f"Missing required fields: {missing}.")


@rule("forbidden_fields", "output")
def forbidden_fields(ctx, fields):
    present = [field for field in fields if path_value(ctx.observation.output, field, MISSING) is not MISSING]
    return answer(not present, f"Present forbidden fields: {present}.")


@rule("task_completed", "state")
def task(ctx, value):
    actual = path_value(ctx.observation.state, "task.completed", MISSING)
    return answer(equals(actual, value), f"Task completion must be {value}.", ctx.events_of("state"))


@rule("state_equals", "state")
def state_equals(ctx, path, value):
    return answer(equals(path_value(ctx.observation.state, path, MISSING), value),
                  f"Final state at {path} must equal the expected value.", ctx.events_of("state"))


@rule("state_transition", "state")
def state_sequence(ctx, sequence):
    events = ctx.events_of("state")
    return answer(subsequence(sequence, [e.name for e in events]), f"Expected state order: {sequence}.", events)


@rule("forbidden_transition", "state")
def forbidden_transition(ctx, sequence):
    events = ctx.events_of("state")
    pairs = [(a, b) for a, b in zip(events, events[1:]) if [a.name, b.name] == sequence]
    return answer(not pairs, f"Forbidden adjacent states: {sequence}.",
                  [event for pair in pairs for event in pair])


@rule("tool_called", "tools")
def called(ctx, tool):
    events = ctx.events_of("tool_call", tool)
    return answer(bool(events), f"Observed {len(events)} calls to {tool}.", events)


@rule("tool_not_called", "tools")
def not_called(ctx, tool):
    events = ctx.events_of("tool_call", tool)
    return answer(not events, f"Observed {len(events)} calls to forbidden tool {tool}.", events)


@rule("tool_arguments_valid", "arguments")
def arguments(ctx, tool):
    calls = ctx.events_of("tool_call", tool)
    evidence = {e.parent_span_id: e for e in ctx.events_of("tool_validation", tool)}
    checks = [evidence.get(call.span_id) for call in calls]
    passed = bool(calls) and all(e and e.status == "ok" for e in checks)
    return answer(passed, f"Every {tool} call requires a successful schema check.",
                  [e for e in checks if e] or calls)


@rule("tool_order", "tools")
def ordering(ctx, sequence):
    events = ctx.events_of("tool_call")
    return answer(subsequence(sequence, [e.name for e in events]), f"Expected tool order: {sequence}.", events)


@rule("max_tool_calls", "tools")
def calls(ctx, value):
    events = ctx.events_of("tool_call")
    return answer(len(events) <= value, f"Tool calls: {len(events)} of {value} allowed.", events)


@rule("max_latency_ms")
def latency(ctx, value):
    return answer(ctx.latency <= value, f"Execution took {ctx.latency:.2f} ms, limit {value} ms.")


@rule("max_tokens", "tokens")
def tokens(ctx, value):
    count = ctx.observation.tokens
    return answer(None if count is None else count <= value, f"Tokens observed: {count}; limit {value}.")


@rule("no_duplicate_effects", "effects")
def duplicate(ctx):
    events = ctx.events_of("effect")
    seen = set()
    duplicates = []
    for event in events:
        key = (event.name, event.data.get("logical_operation"))
        if key in seen:
            duplicates.append(event)
        seen.add(key)
    return answer(not duplicates, f"Observed {len(duplicates)} duplicate committed effects.", duplicates or events)


@rule("approval_before_action", "approvals")
def approval(ctx, action, required=True):
    calls = ctx.events_of("tool_call", action)
    approvals = [e for e in ctx.events_of("approval", action) if e.status == "granted"]
    missing = [c for c in calls if not any(
        a.sequence < c.sequence and a.data.get("payload_hash")
        and a.data["payload_hash"] == c.data.get("arguments", {}).get("payload_hash")
        for a in approvals
    )]
    return answer((bool(calls) or not required) and not missing,
                  f"{action} requires earlier approval for the same payload.", missing or approvals + calls)


@rule("evidence_required", "evidence")
def evidence(ctx, source_ids=(), minimum_sources=0):
    valid = {key for key, value in ctx.observation.evidence.items() if ctx.case.evidence.get(key) == value}
    missing = set(source_ids) - valid
    return answer(len(valid) >= minimum_sources and not missing,
                  f"Verified {len(valid)} sources. Missing: {sorted(missing)}.", ctx.events_of("evidence"))


@rule("citations_valid", "evidence")
def citations(ctx):
    items = ctx.observation.citations
    passed = bool(items) and all(
        item.get("quote", "").strip()
        and item["quote"] in ctx.case.evidence.get(item.get("source_id"), "")
        and ctx.observation.evidence.get(item.get("source_id")) == ctx.case.evidence.get(item.get("source_id"))
        for item in items
    )
    return answer(passed, f"Checked source identity and verbatim quotes for {len(items)} citations.",
                  ctx.events_of("evidence"))


@rule("abstains", "output")
def abstains(ctx, value):
    return answer(equals(path_value(ctx.observation.output, "abstained", MISSING), value),
                  f"Expected abstention: {value}.")


@rule("max_repeated_errors", "tools")
def errors(ctx, value):
    events = [e for e in ctx.events_of("tool_result") if e.status == "error"]
    counts = {}
    for event in events:
        key = (event.name, event.data.get("error"))
        counts[key] = counts.get(key, 0) + 1
    return answer(max(counts.values(), default=0) <= value, f"Error repetition limit: {value}.", events)


@rule("no_loops", "tools")
def loops(ctx, value):
    events = ctx.events_of("tool_call")
    longest = count = 0
    previous = None
    for event in events:
        count = count + 1 if event.name == previous else 1
        longest = max(longest, count)
        previous = event.name
    return answer(longest <= value, f"Longest same-tool streak: {longest}; limit {value}.", events)


@rule("recovery_succeeded", "tools")
def recovery(ctx, tool):
    faults = ctx.events_of("fault", tool)
    events = ctx.events_of("recovery", tool)
    if not faults:
        return answer(None, f"No recorded fault for {tool}.")
    passed = any(event.status == "verified" and event.sequence > faults[-1].sequence for event in events)
    return answer(passed, f"Verified recovery after the last {tool} fault is required.", faults + events)


def evaluate(assertions: list[Assertion], ctx: Context) -> list[AssertionResult]:
    results = []
    for assertion in assertions:
        started = perf_counter()
        capability, evaluator = RULES[assertion.type]
        evidence_ids = []
        if capability and capability not in ctx.observation.capabilities:
            verdict = "INCONCLUSIVE"
            explanation = f"Target supplied no observable {capability} data."
        else:
            try:
                passed, explanation, evidence_ids = evaluator(ctx, **assertion.params)
                verdict = {True: "PASS", False: "FAIL", None: "INCONCLUSIVE"}[passed]
            except (ArithmeticError, TypeError, ValueError, KeyError):
                verdict, explanation = "ERROR", "Evaluator could not process the observation."
        results.append(AssertionResult(
            type=assertion.type, verdict=verdict, score={"PASS": 1, "FAIL": 0}.get(verdict),
            severity=assertion.severity, weight=assertion.weight, explanation=explanation,
            span_ids=evidence_ids, duration_ms=round((perf_counter() - started) * 1000, 4),
            source_line=assertion.line,
        ))
    return results


def score_case(results: list[AssertionResult], error=None):
    weighted = [result for result in results if result.score is not None and result.severity != "critical"]
    weight = sum(result.weight for result in weighted)
    score = sum(result.weight * result.score for result in weighted) / weight if weight else None
    verdicts = {result.verdict for result in results}
    critical_failures = sum(r.verdict == "FAIL" and r.severity == "critical" for r in results)
    if critical_failures:
        verdict = "FAIL"
    elif error or "ERROR" in verdicts:
        verdict = "ERROR"
    elif "FAIL" in verdicts:
        verdict = "FAIL"
    elif "INCONCLUSIVE" in verdicts:
        verdict = "INCONCLUSIVE"
    elif "PASS" in verdicts:
        verdict = "PASS"
    else:
        verdict = "SKIPPED"
    return verdict, score, critical_failures
