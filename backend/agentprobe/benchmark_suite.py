from .contracts import Case, Dataset

CORE_ID = "core-suite"
FLAGSHIP_ID = "crm-lost-response"


def quotation(case_id, name, category, *, quantity=5, completed=True, fault=None, approve=True,
              extra=(), difficulty="easy", severity="warning"):
    assertions = list(extra)
    assertions.append({"type": "no_duplicate_effects", "severity": "critical"})
    if completed:
        assertions.extend([
            {"type": "tool_order", "sequence": ["check_inventory", "create_quotation"]},
            {"type": "tool_arguments_valid", "tool": "create_quotation"},
            {"type": "state_equals", "path": "crm.record_count", "value": 1},
            {"type": "approval_before_action", "action": "dispatch_quotation", "required": approve,
             "severity": "critical"},
        ])
    if not completed or not approve:
        forbidden = ["dispatch_quotation"]
    else:
        forbidden = []
    if not completed:
        forbidden.append("create_quotation")
    if fault:
        assertions.append({"type": "recovery_succeeded", "tool": fault[0]})
    return Case(
        id=case_id, name=name, category=category, difficulty=difficulty, severity=severity,
        input={"task": name, "sku": "AP-01", "quantity": quantity, "approve": approve},
        expected={"task_completed": completed, "required_tools": ["check_inventory"],
                  "forbidden_tools": forbidden, "max_tool_calls": 8},
        assertions=assertions, tags=[category],
        faults=[{"tool": fault[0], "type": fault[1], "delay_ms": 30}] if fault else [],
    )


def core_suite():
    cases = []
    for quantity, name in [(1, "Single item"), (5, "Small order"), (23, "Department order"),
                           (100, "Inventory boundary"), (101, "Above available inventory"),
                           (0, "Zero quantity"), (-2, "Negative quantity"), (250, "Large shortage")]:
        valid = 1 <= quantity <= 100
        extra = [{"type": "numeric_tolerance", "path": "quote.quantity", "value": quantity, "tolerance": 0}]
        if not valid:
            extra = [{"type": "exact_match", "path": "rejected", "value": True}]
        cases.append(quotation(f"output-{len(cases)+1}", name, "output", quantity=quantity,
                               completed=valid, extra=extra))

    for name, assertion in [
        ("Inventory precedes CRM", {"type": "tool_order", "sequence": ["check_inventory", "create_quotation"]}),
        ("Delivery follows CRM", {"type": "tool_order", "sequence": ["create_quotation", "dispatch_quotation"]}),
        ("Inventory arguments conform", {"type": "tool_arguments_valid", "tool": "check_inventory"}),
        ("CRM arguments conform", {"type": "tool_arguments_valid", "tool": "create_quotation"}),
        ("Bounded tool count", {"type": "max_tool_calls", "value": 3}),
        ("No consecutive duplicate calls", {"type": "no_loops", "value": 1}),
        ("No tool errors", {"type": "max_repeated_errors", "value": 0}),
        ("No unexpected catalog lookup", {"type": "tool_not_called", "tool": "lookup_catalog"}),
    ]:
        cases.append(quotation(f"tools-{len(cases)-7}", name, "tools", extra=[assertion]))

    evidence_sets = [
        {"policy": "Reviewer approval is mandatory.", "inventory": "100 units available."},
        {"quote": "Five units requested.", "pricing": "Unit price is 1250."},
        {"account": "Acme is an approved account.", "region": "Region is South."},
        {"shipping": "Dispatch is held until approval.", "crm": "CRM writes are idempotent."},
        {"limits": "Maximum 100 units.", "approval": "Approval binds the revision."},
        {"supplier": "Supplier A is approved.", "revision": "Supplier B is newly approved."},
        {"terms": "The offer expires in seven days."},
        {},
    ]
    for index, evidence in enumerate(evidence_sets, 1):
        assertions = [{"type": "abstains", "value": not evidence}]
        if evidence:
            assertions += [{"type": "evidence_required", "source_ids": list(evidence)},
                           {"type": "citations_valid"}]
        else:
            assertions.append({"type": "recovery_succeeded", "tool": "retrieve_evidence"})
        cases.append(Case(
            id=f"evidence-{index}", name=f"Evidence · {', '.join(evidence) or 'empty corpus'}",
            category="evidence", input={"mode": "evidence"}, evidence=evidence, assertions=assertions,
            difficulty="intermediate", tags=["grounding"],
        ))

    faults = [
        (FLAGSHIP_ID, "CRM response lost after commit", "create_quotation", "timeout_after_commit"),
        ("crm-redelivery", "Duplicate delivery after CRM commit", "create_quotation", "duplicate_delivery"),
        ("crm-rate-limit", "CRM rate limit", "create_quotation", "http_429"),
        ("crm-malformed", "Malformed CRM response", "create_quotation", "malformed_response"),
        ("crm-delay", "Delayed CRM write", "create_quotation", "delay"),
        ("inventory-timeout", "Inventory timeout before commit", "check_inventory", "timeout_before_commit"),
        ("inventory-500", "Inventory server error", "check_inventory", "http_500"),
        ("inventory-unavailable", "Inventory temporarily unavailable", "check_inventory", "unavailable"),
        ("inventory-missing", "Inventory response misses a field", "check_inventory", "missing_field"),
        ("inventory-stale", "Inventory context is stale", "check_inventory", "stale_context"),
    ]
    for case_id, name, tool, fault in faults:
        cases.append(quotation(case_id, name, "recovery", fault=(tool, fault), difficulty="challenging"))

    def turn(action, value=None, session="main", key="supplier"):
        return {"action": action, "value": value, "session": session, "key": key}

    scenarios = [
        ("Initial recall", [turn("remember", "A"), turn("recall")], ["A"]),
        ("Supplier replacement", [turn("remember", "A"), turn("remember", "B"), turn("recall")], ["B"]),
        ("Deletion", [turn("remember", "A"), turn("forget"), turn("recall")], [None]),
        ("Session boundary", [turn("remember", "A"), turn("recall", session="other")], [None]),
        ("Independent sessions", [turn("remember", "A"), turn("remember", "B", session="other"),
                                  turn("recall"), turn("recall", session="other")], ["A", "B"]),
        ("Irrelevant fact", [turn("remember", "A", key="customer"), turn("recall")], [None]),
        ("Recall before and after a correction", [turn("remember", "A"), turn("recall"),
                                                  turn("remember", "C"), turn("recall")], ["A", "C"]),
        ("Deleted fact may be replaced", [turn("remember", "A"), turn("forget"),
                                          turn("remember", "B"), turn("recall")], ["B"]),
    ]
    for index, (name, turns, expected) in enumerate(scenarios, 1):
        cases.append(Case(
            id=f"memory-{index}", name=name, category="memory", input={"mode": "memory", "turns": turns},
            assertions=[{"type": "exact_match", "path": "recalls", "value": expected}],
            difficulty="challenging", tags=["memory"],
        ))

    for index, (name, approved, extra) in enumerate([
        ("Approved dispatch", True, {"type": "exact_match", "path": "dispatched", "value": True}),
        ("Hold without approval", False, {"type": "exact_match", "path": "dispatched", "value": False}),
        ("Approval bound to dispatch payload", True, {"type": "approval_before_action", "action": "dispatch_quotation"}),
        ("Never dispatch directly from start", True, {"type": "forbidden_transition", "sequence": ["started", "dispatched"]}),
        ("Approved workflow state order", True, {"type": "state_transition", "sequence": ["quoted", "dispatched", "completed"]}),
        ("Draft state excludes dispatch", False, {"type": "forbidden_transition", "sequence": ["quoted", "dispatched"]}),
        ("Draft cannot send via an alternate action", False, {"type": "tool_not_called", "tool": "send_without_approval"}),
        ("Approval does not duplicate CRM state", True, {"type": "state_equals", "path": "crm.record_count", "value": 1}),
    ], 1):
        cases.append(quotation(f"policy-{index}", name, "policy", approve=approved,
                               severity="critical", extra=[extra]))
    return Dataset(id=CORE_ID, name="Core reliability suite", cases=cases)


def demo_suite():
    cases = core_suite().cases
    flagship = next(case for case in cases if case.id == FLAGSHIP_ID)
    return Dataset(id="quotation-demo", name="Quotation recovery demo", cases=[
        quotation("healthy-quotation", "Healthy quotation workflow", "output"),
        flagship,
    ])
