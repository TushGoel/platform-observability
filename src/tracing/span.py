"""
Distributed tracing — spans, trace context propagation, and timing.

Instrument each operation with a span; nested spans share the trace ID
so the request path can be reconstructed from a single trace ID.

Modelled on OpenTelemetry span/context concepts. Moving to the OTel SDK
means changing calls to start_as_current_span. Cross-service: pass
trace_id explicitly (no header inject/extract).
"""

import time
import uuid
import contextlib
from dataclasses import dataclass, field
from typing import Optional, Generator


@dataclass
class SpanContext:
    trace_id: str
    span_id: str
    parent_span_id: Optional[str] = None


@dataclass
class Span:
    name: str
    context: SpanContext
    start_time: float = field(default_factory=time.monotonic)
    end_time: Optional[float] = None
    attributes: dict = field(default_factory=dict)
    error: Optional[str] = None

    def set_attribute(self, key: str, value) -> None:
        self.attributes[key] = value

    def record_error(self, exc: Exception) -> None:
        self.error = f"{type(exc).__name__}: {exc}"

    def end(self) -> None:
        self.end_time = time.monotonic()

    @property
    def duration_ms(self) -> Optional[float]:
        if self.end_time is None:
            return None
        return (self.end_time - self.start_time) * 1000

    def __str__(self) -> str:
        duration = f"{self.duration_ms:.1f}ms" if self.duration_ms else "in-progress"
        error_str = f" ERROR={self.error}" if self.error else ""
        return (
            f"[{self.context.trace_id[:8]}] "
            f"{self.name} ({duration}){error_str}"
        )


class Tracer:
    """
    Lightweight distributed tracer.

    Creates spans with trace context and records them in memory.
    Modelled on OpenTelemetry span/context concepts (not API-compatible).

    Usage:
        tracer = Tracer(service_name="deployment-service")

        with tracer.start_span("validate_deployment") as span:
            span.set_attribute("deployment_id", "d-123")
            result = validate(...)
    """

    def __init__(self, service_name: str) -> None:
        self.service_name = service_name
        self._spans: list[Span] = []
        self._current_trace_id: Optional[str] = None
        self._current_span_id: Optional[str] = None

    def new_trace(self) -> str:
        """Start a new distributed trace. Returns the trace ID."""
        self._current_trace_id = str(uuid.uuid4()).replace("-", "")[:16]
        self._current_span_id = None
        return self._current_trace_id

    @contextlib.contextmanager
    def start_span(
        self,
        name: str,
        trace_id: Optional[str] = None,
    ) -> Generator[Span, None, None]:
        """Context manager that creates, yields, and closes a span."""
        prev_trace_id = self._current_trace_id
        tid = trace_id or self._current_trace_id or self.new_trace()
        span_id = str(uuid.uuid4()).replace("-", "")[:8]
        parent_id = self._current_span_id

        ctx = SpanContext(
            trace_id=tid,
            span_id=span_id,
            parent_span_id=parent_id,
        )
        span = Span(name=f"{self.service_name}/{name}", context=ctx)

        prev_span_id = self._current_span_id
        self._current_span_id = span_id
        self._current_trace_id = tid

        try:
            yield span
        except Exception as exc:
            span.record_error(exc)
            raise
        finally:
            span.end()
            self._spans.append(span)
            self._current_span_id = prev_span_id
            self._current_trace_id = prev_trace_id

    def get_trace(self, trace_id: str) -> list[Span]:
        return [s for s in self._spans if s.context.trace_id == trace_id]

    def all_spans(self) -> list[Span]:
        return list(self._spans)
