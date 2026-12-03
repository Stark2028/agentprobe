# Assertion DSL

A version 1 document has a name, a version, and a list of assertions. Use JSON or safe YAML. Each assertion is compiled into a typed instance with parameters, weight, severity, and the source line available during validation. Specify multiple assertions to require all applicable checks. The v1 grammar has no nested OR nodes.

```yaml
name: quotation-validation
version: 1
assertions:
  - type: tool_order
    sequence: [check_inventory, create_quotation]
  - type: no_duplicate_effects
    severity: critical
  - type: state_equals
    path: task.status
    value: completed
```

Run `agentprobe validate evals/quotation.yaml` or call `POST /api/specs/validate`. To execute the YAML against a case, apply it in Dataset Studio or call `POST /api/datasets/{dataset_id}/cases/{case_id}/spec` with a JSON body containing `text`. Apply creates a new version and replaces the case’s explicit assertion list. The case’s `expected` fields continue to generate their corresponding assertions.

Values have type-dependent validation. Paths are dot-separated object fields. Array indexing, executable expressions, external JSON Schema references, YAML anchors and aliases are unavailable.

| Family | Assertion types |
| --- | --- |
| Output | `exact_match`, `normalized_text`, `numeric_tolerance`, `json_schema`, `required_fields`, `forbidden_fields`, `abstains` |
| State | `task_completed`, `state_equals`, `state_transition`, `forbidden_transition` |
| Tools | `tool_called`, `tool_not_called`, `tool_arguments_valid`, `tool_order`, `max_tool_calls`, `max_repeated_errors`, `no_loops` |
| Policy and recovery | `no_duplicate_effects`, `approval_before_action`, `recovery_succeeded` |
| Evidence and budgets | `evidence_required`, `citations_valid`, `max_latency_ms`, `max_tokens` |

See the [parameter definitions](../backend/agentprobe/dsl.py).
