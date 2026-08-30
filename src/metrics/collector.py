"""
Metrics collector — counters, gauges, histograms, and latency percentiles.

Production pattern: instrument every service boundary. Emit to your
metrics backend (CloudWatch, Prometheus, Datadog) from a single collector
so you can swap backends without changing instrumentation code.
"""

import time
import math
from dataclasses import dataclass, field
from typing import Optional
from collections import defaultdict


@dataclass
class MetricPoint:
    name: str
    value: float
    labels: dict[str, str] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


class MetricsCollector:
    """
    In-process metrics collector.

    Tracks counters, gauges, and histograms. In production,
    flush to CloudWatch, Prometheus, or Datadog periodically.

    Usage:
        metrics = MetricsCollector(namespace="MyService")
        metrics.increment("requests.total", labels={"endpoint": "/api/v1"})
        metrics.record_latency("request.duration", latency_ms=142.3)
        print(metrics.summary())
    """

    def __init__(self, namespace: str = "platform") -> None:
        self.namespace = namespace
        self._counters: dict[str, float] = defaultdict(float)
        self._gauges: dict[str, float] = {}
        self._histograms: dict[str, list[float]] = defaultdict(list)

    def _key(self, name: str, labels: Optional[dict] = None) -> str:
        if not labels:
            return f"{self.namespace}.{name}"
        label_str = ",".join(f"{k}={v}" for k, v in sorted(labels.items()))
        return f"{self.namespace}.{name}{{{label_str}}}"

    def increment(self, name: str, value: float = 1.0, labels: Optional[dict] = None) -> None:
        """Increment a counter metric."""
        self._counters[self._key(name, labels)] += value

    def gauge(self, name: str, value: float, labels: Optional[dict] = None) -> None:
        """Set a gauge metric (point-in-time value)."""
        self._gauges[self._key(name, labels)] = value

    def record_latency(self, name: str, latency_ms: float, labels: Optional[dict] = None) -> None:
        """Record a latency observation in milliseconds."""
        self._histograms[self._key(name, labels)].append(latency_ms)

    def get_counter(self, name: str, labels: Optional[dict] = None) -> float:
        return self._counters.get(self._key(name, labels), 0.0)

    def get_gauge(self, name: str, labels: Optional[dict] = None) -> Optional[float]:
        return self._gauges.get(self._key(name, labels))

    def percentile(self, name: str, p: float, labels: Optional[dict] = None) -> Optional[float]:
        """Compute a latency percentile (e.g. p=0.95 for p95)."""
        values = self._histograms.get(self._key(name, labels), [])
        if not values:
            return None
        sorted_values = sorted(values)
        idx = max(0, math.ceil(p * len(sorted_values)) - 1)
        return sorted_values[idx]

    def summary(self) -> str:
        lines = [f"[{self.namespace}] Metrics Summary", "─" * 50]
        for key, val in sorted(self._counters.items()):
            lines.append(f"  counter  {key} = {val:.0f}")
        for key, val in sorted(self._gauges.items()):
            lines.append(f"  gauge    {key} = {val:.2f}")
        for key, values in sorted(self._histograms.items()):
            if values:
                p50 = self.percentile(key.split(".", 1)[1].split("{")[0], 0.50)
                p95 = self.percentile(key.split(".", 1)[1].split("{")[0], 0.95)
                lines.append(f"  latency  {key}: p50={p50:.1f}ms p95={p95:.1f}ms n={len(values)}")
        return "\n".join(lines)
