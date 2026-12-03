import json
from dataclasses import dataclass
from math import isfinite
from typing import Any

import yaml
from pydantic import Field
from yaml.tokens import AliasToken, AnchorToken

from .contracts import Case, Contract, Name, Severity
from .util import check_schema

EVALUATOR_VERSION = "1.0.0"

PARAMETERS = {
    "exact_match": ("value",), "normalized_text": ("value",),
    "numeric_tolerance": ("value", "tolerance"), "json_schema": ("schema",),
    "required_fields": ("fields",), "forbidden_fields": ("fields",),
    "task_completed": ("value",), "state_equals": ("path", "value"),
    "state_transition": ("sequence",), "tool_called": ("tool",),
    "tool_not_called": ("tool",), "tool_arguments_valid": ("tool",),
    "tool_order": ("sequence",), "max_tool_calls": ("value",),
    "max_latency_ms": ("value",), "max_tokens": ("value",),
    "no_duplicate_effects": (), "approval_before_action": ("action",),
    "evidence_required": (), "citations_valid": (), "abstains": ("value",),
    "max_repeated_errors": ("value",), "no_loops": ("value",),
    "recovery_succeeded": ("tool",), "forbidden_transition": ("sequence",),
}
OPTIONAL = {
    "exact_match": ("path",), "normalized_text": ("path",), "numeric_tolerance": ("path",),
    "evidence_required": ("source_ids", "minimum_sources"), "approval_before_action": ("required",),
}


class Header(Contract):
    name: Name
    version: int = Field(ge=1, le=1, strict=True)
    assertions: list[dict[str, Any]] = Field(min_length=1, max_length=96)


class AssertionMetadata(Contract):
    weight: float = Field(default=1, gt=0, le=100, strict=True)
    severity: Severity = "warning"


@dataclass(frozen=True)
class Assertion:
    type: str
    params: dict[str, Any]
    weight: float
    severity: Severity
    line: int | None = None


class UniqueSafeLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = set()
        for key, _ in node.value:
            if not isinstance(key, yaml.ScalarNode) or key.tag != "tag:yaml.org,2002:str":
                raise ValueError("YAML object keys must be strings.")
            if key.value in keys:
                raise ValueError(f"Duplicate key at line {key.start_mark.line + 1}.")
            keys.add(key.value)
        return super().construct_mapping(node, deep=deep)


def compile_assertion(raw, line=None) -> Assertion:
    kind = raw.get("type")
    if not isinstance(kind, str) or kind not in PARAMETERS:
        raise ValueError("Unknown assertion type.")
    keys = set(raw) - {"type", "weight", "severity"}
    required = set(PARAMETERS[kind])
    allowed = required | set(OPTIONAL.get(kind, ()))
    if required - keys or keys - allowed:
        raise ValueError(f"{kind} parameters must include {sorted(required)} and may include {sorted(allowed - required)}.")
    metadata = AssertionMetadata.model_validate({k: raw[k] for k in ("severity", "weight") if k in raw})
    params = {k: raw[k] for k in keys}
    for key, value in params.items():
        if key in {"path", "tool", "action"}:
            valid = isinstance(value, str) and 0 < len(value) <= 150
        elif key in {"sequence", "fields", "source_ids"}:
            valid = (
                isinstance(value, list) and 0 < len(value) <= 64
                and all(isinstance(item, str) and 0 < len(item) <= 150 for item in value)
            )
        elif key == "schema":
            valid = isinstance(value, dict)
            if valid:
                check_schema(value)
        elif key in {"required"} or (key == "value" and kind in {"task_completed", "abstains"}):
            valid = type(value) is bool
        elif key == "minimum_sources" or (key == "value" and kind.startswith(("max_", "no_loops"))):
            valid = type(value) is int and 0 <= value <= 10000000
        elif key == "tolerance" or (key == "value" and kind == "numeric_tolerance"):
            valid = type(value) in (float, int) and abs(value) <= 1e100 and isfinite(value)
            valid = valid and (key != "tolerance" or value >= 0)
        elif key == "value" and kind == "normalized_text":
            valid = isinstance(value, str)
        else:
            json.dumps(value, allow_nan=False)
            valid = True
        if not valid:
            raise ValueError(f"{kind}.{key} has an invalid value.")
    if kind == "forbidden_transition" and len(params["sequence"]) != 2:
        raise ValueError("forbidden_transition requires exactly two states.")
    return Assertion(kind, params, metadata.weight, metadata.severity, line)


def compile_spec(text: str) -> list[Assertion]:
    if len(text) > 96_000:
        raise ValueError("Specification exceeds 96,000 characters.")
    try:
        depth = 0
        for count, token in enumerate(yaml.scan(text)):
            if isinstance(token, (AliasToken, AnchorToken)):
                raise ValueError("YAML anchors and aliases are unavailable.")
            if type(token).__name__ in {"BlockMappingStartToken", "BlockSequenceStartToken",
                                       "FlowMappingStartToken", "FlowSequenceStartToken"}:
                depth += 1
            if type(token).__name__ in {"BlockEndToken", "FlowMappingEndToken", "FlowSequenceEndToken"}:
                depth -= 1
            if depth > 24 or count > 18000:
                raise ValueError("Specification exceeds the YAML depth or token limit.")
        root = yaml.compose(text, Loader=UniqueSafeLoader)
        values = yaml.load(text, Loader=UniqueSafeLoader)
        header = Header.model_validate(values)
    except yaml.YAMLError as exc:
        loc = getattr(exc, "problem_mark", None)
        suffix = f" at line {loc.line + 1}" if loc else ""
        raise ValueError(f"Invalid or unsupported YAML{suffix}.") from exc
    nodes = next(node.value for key, node in root.value if key.value == "assertions")
    results = []
    for raw, node in zip(header.assertions, nodes, strict=True):
        line = node.start_mark.line + 1
        try:
            results.append(compile_assertion(raw, line))
        except ValueError as exc:
            raise ValueError(f"Line {line}: {exc}") from exc
    return results


def compile_case(case: Case) -> list[Assertion]:
    expected = case.expected
    standard = [{"type": "tool_called", "tool": tool} for tool in expected.required_tools]
    standard.extend({"type": "tool_not_called", "tool": tool} for tool in expected.forbidden_tools)
    for name in ("task_completed", "max_tool_calls", "max_latency_ms"):
        value = getattr(expected, name)
        if value is not None:
            standard.append({"type": name, "value": value})
    if expected.required_evidence:
        standard.append({"type": "evidence_required", "source_ids": expected.required_evidence})
    assertions = [compile_assertion({"severity": case.severity, **raw}) for raw in standard + case.assertions]
    if not assertions:
        raise ValueError(f"Case {case.id} must define at least one assertion.")
    return assertions
