from time import perf_counter
from uuid import uuid4

from .contracts import Event
from .util import redact, utc


class Trace:
    def __init__(self, tool_budget: int):
        self.id = uuid4().hex
        self.root = uuid4().hex[:16]
        self.tool_budget = tool_budget
        self.events: list[Event] = []
        self.started = perf_counter()
        self.calls = 0

    @property
    def elapsed_ms(self):
        return round((perf_counter() - self.started) * 1000, 3)

    def add(self, kind, name, status="ok", *, span_id=None, parent=None, **data):
        event = Event(
            sequence=len(self.events) + 1, span_id=span_id or uuid4().hex[:16],
            parent_span_id=parent or self.root, kind=kind, name=name, status=status,
            at=utc(), data=redact(data),
        )
        self.events.append(event)
        return event.span_id

    def start_tool(self, name, arguments):
        if self.calls >= self.tool_budget:
            raise RuntimeError("tool_budget_exceeded")
        self.calls += 1
        return self.add("tool_call", name, "started", arguments=arguments)

    def finish(self, status):
        self.events.insert(0, Event(
            sequence=0, span_id=self.root, parent_span_id=None, kind="execution",
            name="Agent execution", status=status,
            at=self.events[0].at if self.events else utc(), data={"duration_ms": self.elapsed_ms},
        ))
