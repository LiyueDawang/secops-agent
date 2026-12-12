"""OTel 节点 span 测试（不依赖 collector）。"""

from __future__ import annotations

import secops.agent.observability.observability as observability


class FakeSpan:
    def __init__(self, name):
        self.name = name
        self.attributes = {}
        self.ended = False
        self.status = None

    def set_attribute(self, key, value):
        self.attributes[key] = value

    def set_status(self, status):
        self.status = status

    def end(self, end_time=None):
        self.ended = True


class FakeTracer:
    def __init__(self):
        self.spans = []

    def start_span(self, name, start_time=None):
        span = FakeSpan(name)
        self.spans.append(span)
        return span


def test_record_step_creates_span(monkeypatch):
    tracer = FakeTracer()
    monkeypatch.setattr(observability, "_TRACER", tracer)
    observability.record_step(
        "classify",
        "INC-OTEL-1",
        "t1",
        "ok",
        42,
        prompt_tokens=10,
        completion_tokens=5,
        total_tokens=15,
        cost_usd=0.0001,
    )
    span = tracer.spans[0]
    assert span.name == "node.classify"
    assert span.attributes["secops.run_id"] == "INC-OTEL-1"
    assert span.attributes["gen_ai.usage.total_tokens"] == 15
    assert span.ended is True


def test_record_step_marks_error(monkeypatch):
    tracer = FakeTracer()
    monkeypatch.setattr(observability, "_TRACER", tracer)
    observability.record_step(
        "decide", "INC-OTEL-2", "t1", "error", 3, error="boom"
    )
    assert tracer.spans[0].status is not None
    assert tracer.spans[0].ended is True
