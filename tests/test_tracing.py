"""Tests for distributed tracing."""

import pytest
from src.tracing import Tracer


def test_span_records_duration():
    tracer = Tracer("test-service")
    with tracer.start_span("my_operation") as span:
        pass  # instant
    assert span.duration_ms is not None
    assert span.duration_ms >= 0


def test_span_records_error():
    tracer = Tracer("test-service")
    with pytest.raises(ValueError):
        with tracer.start_span("failing_op") as span:
            raise ValueError("something broke")
    assert span.error is not None
    assert "ValueError" in span.error


def test_trace_propagation():
    tracer = Tracer("test-service")
    trace_id = tracer.new_trace()
    with tracer.start_span("parent") as parent:
        with tracer.start_span("child") as child:
            pass
    assert parent.context.trace_id == trace_id
    assert child.context.trace_id == trace_id
    assert child.context.parent_span_id == parent.context.span_id


def test_span_attributes():
    tracer = Tracer("test-service")
    with tracer.start_span("deploy") as span:
        span.set_attribute("deployment_id", "d-abc")
        span.set_attribute("environment", "prod")
    assert span.attributes["deployment_id"] == "d-abc"
    assert span.attributes["environment"] == "prod"


def test_get_trace_returns_all_spans():
    tracer = Tracer("test-service")
    trace_id = tracer.new_trace()
    with tracer.start_span("op1"):
        with tracer.start_span("op2"):
            pass
    spans = tracer.get_trace(trace_id)
    assert len(spans) == 2


def test_separate_root_spans_get_separate_traces():
    tracer = Tracer("test-service")
    with tracer.start_span("first") as first:
        pass
    with tracer.start_span("second") as second:
        pass
    assert first.context.trace_id != second.context.trace_id


def test_child_inherits_explicit_trace_id():
    tracer = Tracer("test-service")
    with tracer.start_span("remote_parent", trace_id="abcd1234abcd1234") as parent:
        with tracer.start_span("child") as child:
            pass
    assert child.context.trace_id == "abcd1234abcd1234"
    assert child.context.parent_span_id == parent.context.span_id
