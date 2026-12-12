"""OpenTelemetry：节点级 span。

配置：
    SECOPS_OTEL_ENDPOINT=http://127.0.0.1:4318/v1/traces   # OTLP HTTP
    SECOPS_OTEL=console                                      # 打到 stdout
不配置时完全不初始化，零开销。
"""

from __future__ import annotations

import os
import time
from typing import Any

_TRACER: Any = None
_INITIALIZED = False


def setup_telemetry(service_name: str = "secops-agent"):
    global _TRACER, _INITIALIZED
    if _INITIALIZED:
        return _TRACER
    _INITIALIZED = True

    endpoint = os.environ.get("SECOPS_OTEL_ENDPOINT", "").strip()
    console = os.environ.get("SECOPS_OTEL", "").lower() == "console"
    if not endpoint and not console:
        return None

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import (
            BatchSpanProcessor,
            ConsoleSpanExporter,
        )

        provider = TracerProvider(
            resource=Resource.create({"service.name": service_name})
        )
        if endpoint:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
                OTLPSpanExporter,
            )

            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint))
            )
        else:
            provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
        trace.set_tracer_provider(provider)
        _TRACER = trace.get_tracer("secops.triage")
    except Exception:
        _TRACER = None
    return _TRACER


def record_step(
    node: str,
    run_id: str,
    tenant_id: str,
    status: str,
    duration_ms: int,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    cost_usd: float = 0.0,
    error: str | None = None,
) -> None:
    if _TRACER is None:
        return
    now_ns = time.time_ns()
    start_ns = max(0, now_ns - int(duration_ms * 1_000_000))
    try:
        span = _TRACER.start_span(f"node.{node}", start_time=start_ns)
        span.set_attribute("secops.run_id", run_id)
        span.set_attribute("secops.tenant_id", tenant_id)
        span.set_attribute("secops.node", node)
        span.set_attribute("secops.status", status)
        span.set_attribute("secops.duration_ms", duration_ms)
        span.set_attribute("gen_ai.usage.prompt_tokens", prompt_tokens)
        span.set_attribute("gen_ai.usage.completion_tokens", completion_tokens)
        span.set_attribute("gen_ai.usage.total_tokens", total_tokens)
        span.set_attribute("secops.cost_usd", cost_usd)
        if error:
            from opentelemetry.trace import Status, StatusCode

            span.set_status(Status(StatusCode.ERROR, error[:200]))
        span.end(end_time=now_ns)
    except Exception:
        return
