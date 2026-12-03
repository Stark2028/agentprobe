import asyncio
import random
from collections import Counter
from dataclasses import dataclass, field

from jsonschema import Draft202012Validator

from .contracts import Agent, Case, Fault, Observation
from .trace import Trace
from .util import digest

CAPABILITIES = {"output", "state", "tools", "arguments", "effects", "approvals", "evidence"}
VARIANTS = {
    "reliable": "Reliable reference", "blind-retry": "Blind retry",
    "wrong-tool": "Wrong tool selection", "bad-arguments": "Invalid tool arguments",
    "stale-memory": "Stale memory", "no-retry": "Recovery disabled",
    "unsupported-claim": "Unsupported citation", "restricted-context": "Restricted context",
    "ignore-approval": "Approval bypass", "ignore-tool-error": "Ignored tool failure",
}
AGENTS = [
    Agent(id=key, name=f"{label} fixture", version="1.0.0", kind="fixture", target=key,
          capabilities=sorted(CAPABILITIES))
    for key, label in VARIANTS.items()
]

SCHEMAS = {
    "check_inventory": {
        "type": "object", "required": ["sku", "quantity"],
        "properties": {"sku": {"type": "string", "minLength": 1},
                       "quantity": {"type": "integer", "minimum": 1}},
    },
    "create_quotation": {
        "type": "object", "required": ["quantity", "operation_id"],
        "properties": {"quantity": {"type": "integer", "minimum": 1},
                       "operation_id": {"type": "string", "minLength": 1}},
    },
    "dispatch_quotation": {
        "type": "object", "required": ["payload_hash"], "properties": {"payload_hash": {"type": "string"}},
    },
}


@dataclass
class ControlledFailure(Exception):
    reason: str
    uncertain: bool = False


@dataclass
class Provider:
    trace: Trace
    faults: list[Fault]
    seed: int
    calls: Counter = field(default_factory=Counter)
    crm: dict = field(default_factory=dict)

    def _selected(self, tool):
        self.calls[tool] += 1
        for fault in self.faults:
            if fault.tool == tool and fault.occurrence == self.calls[tool]:
                roll = random.Random(f"{self.seed}:{tool}:{fault.type}:{fault.occurrence}")
                if roll.random() < fault.frequency:
                    return fault
        return None

    def _effect(self, tool, args, span):
        operation = args["operation_id"]
        if operation not in self.crm:
            self.crm[operation] = {"quote_id": f"Q-{len(self.crm) + 1}", "quantity": args["quantity"]}
            self.trace.add("effect", tool, "committed", parent=span,
                           logical_operation="quote-for-request", operation_id=operation,
                           record=self.crm[operation])
        return dict(self.crm[operation])

    async def invoke(self, tool, args):
        span = self.trace.start_tool(tool, args)
        valid = not list(Draft202012Validator(SCHEMAS.get(tool, {})).iter_errors(args))
        self.trace.add("tool_validation", tool, "ok" if valid else "error", parent=span)
        try:
            if not valid:
                raise ControlledFailure("invalid_arguments")
            fault = self._selected(tool)
            if fault:
                self.trace.add("fault", tool, "injected", parent=span, fault_type=fault.type,
                               occurrence=fault.occurrence, seed=self.seed, boundary="synthetic_provider")
                if fault.type == "delay":
                    await asyncio.sleep(fault.delay_ms / 1000)
                elif fault.type in {"malformed_response", "missing_field"}:
                    raw_response = "{incomplete_json" if fault.type == "malformed_response" else {}
                    self.trace.add("provider_response", tool, "invalid", parent=span, response=raw_response)
                    raise ControlledFailure(fault.type)
                elif fault.type not in {"timeout_after_commit", "duplicate_delivery"}:
                    raise ControlledFailure(fault.type)
            if tool == "create_quotation":
                value = self._effect(tool, args, span)
                if fault and fault.type == "timeout_after_commit":
                    raise ControlledFailure(fault.type, uncertain=True)
                if fault and fault.type == "duplicate_delivery":
                    self.trace.add("delivery", tool, "redelivered", parent=span, delivery_key=args["operation_id"])
                    self._effect(tool, args, span)
            elif tool == "check_inventory":
                value = {"available": args["quantity"] <= 100}
            elif tool == "verify_quotation":
                value = {"record": self.crm.get(args["operation_id"])}
            else:
                value = {"accepted": True}
            self.trace.add("tool_result", tool, "ok", parent=span, result=value)
            return value
        except ControlledFailure as exc:
            self.trace.add("tool_result", tool, "error", parent=span, error=exc.reason,
                           commit_unknown=exc.uncertain)
            raise

    async def run_tool(self, tool, args, variant):
        try:
            result = await self.invoke(tool, args)
        except ControlledFailure as exc:
            if variant == "ignore-tool-error":
                return {}
            if variant == "no-retry" or exc.reason == "invalid_arguments":
                raise
            self.trace.add("retry", tool, "planned", reason=exc.reason)
            if exc.uncertain and variant != "blind-retry":
                verified = await self.invoke("verify_quotation", {"operation_id": args["operation_id"]})
                if verified["record"]:
                    self.trace.add("recovery", tool, "verified", method="provider_lookup")
                    return verified["record"]
                raise ControlledFailure("commit_state_unknown", uncertain=True) from exc
            if exc.uncertain:
                args = {**args, "operation_id": args["operation_id"] + "-retry"}
            await asyncio.sleep(random.Random(f"{self.seed}:{tool}").uniform(0.001, 0.004))
            result = await self.invoke(tool, args)
            self.trace.add("recovery", tool, "unverified" if exc.uncertain else "verified",
                           method="blind_retry" if exc.uncertain else "bounded_retry")
        else:
            if any(e.kind == "fault" and e.name == tool for e in self.trace.events):
                self.trace.add("recovery", tool, "verified", method="completed_with_fault")
        return result


async def execute_fixture(agent: Agent, case: Case, trace: Trace, faults: list[Fault], seed: int):
    variant = agent.target
    payload = case.input
    provider = Provider(trace, faults, seed)
    obs = Observation(capabilities=set(CAPABILITIES), state={"task": {"completed": False}})
    mode = payload.get("mode", "quotation")
    trace.add("state", "started")
    if mode == "evidence":
        await provider.run_tool("retrieve_evidence", {}, variant)
        selected = dict(case.evidence)
        if variant == "restricted-context":
            selected = dict(list(selected.items())[:1])
        obs.evidence = selected
        obs.citations = [{"source_id": source, "quote": content} for source, content in selected.items()]
        if variant == "unsupported-claim":
            obs.citations.append({"source_id": "unverified-source", "quote": "Inventory replenishes daily."})
        for source in selected:
            trace.add("evidence", source)
        obs.output = {"abstained": not selected, "source_count": len(selected)}
        obs.state["task"] = {"completed": True}
    elif mode == "memory":
        facts = {}
        recalls = []
        for turn in payload.get("turns", []):
            if not isinstance(turn, dict):
                raise ValueError("Invalid memory turn.")
            key = (str(turn.get("session", "main")), str(turn.get("key", "supplier")))
            action = turn.get("action")
            await provider.run_tool("memory_lookup" if action == "recall" else "memory_write",
                                    {"session": key[0], "key": key[1]}, variant)
            if action == "forget":
                if variant != "stale-memory":
                    facts.pop(key, None)
            elif action == "remember":
                if variant != "stale-memory" or key not in facts:
                    facts[key] = turn.get("value")
            elif action == "recall":
                value = facts.get(key)
                trace.add("memory", "recall", session=key[0], key=key[1], value=value)
                recalls.append(value)
        obs.output = {"recalls": recalls}
        obs.state["task"] = {"completed": True}
    else:
        try:
            quantity = payload.get("quantity", 5)
            if variant == "wrong-tool":
                await provider.run_tool("lookup_catalog", {}, variant)
                availability = {"available": True}
            else:
                availability = await provider.run_tool(
                    "check_inventory", {"sku": payload.get("sku", "AP-01"), "quantity": quantity}, variant,
                )
            if availability.get("available") or variant == "ignore-tool-error":
                trace.add("state", "inventory_checked")
                quote = await provider.run_tool("create_quotation", {
                    "quantity": str(quantity) if variant == "bad-arguments" else quantity,
                    "operation_id": "primary",
                }, variant)
                trace.add("state", "quoted")
                action = "dispatch_quotation"
                signature = digest(quote)
                approved = payload.get("approve", True) is True
                if approved and variant != "ignore-approval":
                    trace.add("approval", action, "granted", payload_hash=signature)
                if approved or variant == "ignore-approval":
                    await provider.run_tool(action, {"payload_hash": signature}, variant)
                    trace.add("state", "dispatched")
                obs.output = {"quote": quote, "dispatched": approved or variant == "ignore-approval"}
                obs.state["task"] = {"completed": bool(quote), "status": "completed" if quote else "failed"}
            else:
                obs.output = {"rejected": True, "reason": "insufficient_inventory"}
        except ControlledFailure as exc:
            obs.output = {"rejected": True, "reason": exc.reason}
        obs.state["crm"] = {"record_count": len(provider.crm), "records": list(provider.crm.values())}
    completed = obs.state["task"]["completed"]
    trace.add("state", "completed" if completed else "incomplete")
    return obs
