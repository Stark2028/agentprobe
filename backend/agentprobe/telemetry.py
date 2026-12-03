import os
from functools import lru_cache


@lru_cache(maxsize=1)
def exporter():
    url = os.getenv("AGENTPROBE_OTLP_TRACES_URL")
    if not url:
        return None
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": "agentprobe-worker"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(
        endpoint=url, timeout=3, headers={"Content-Type": "application/x-protobuf"},
    )))
    return provider.get_tracer("agentprobe.execution")


def export_case(body, started_ns, finished_ns):
    tracer = exporter()
    if tracer is None:
        return
    attributes = {
        "agentprobe.run_id": body["run_id"], "agentprobe.case_id": body["case_id"],
        "agentprobe.trace_id": body["trace_id"], "agentprobe.execution.verdict": body["verdict"],
        "agentprobe.execution.duration_ms": body["latency_ms"],
        "agentprobe.execution.critical_failures": body["critical_failures"],
    }
    span = tracer.start_span("evaluation.case", attributes=attributes, start_time=started_ns)
    span.end(end_time=finished_ns)
