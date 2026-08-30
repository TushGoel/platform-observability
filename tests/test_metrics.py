"""Tests for metrics collection."""

import pytest
from src.metrics import MetricsCollector


def test_counter_increments():
    m = MetricsCollector("svc")
    m.increment("requests")
    m.increment("requests")
    assert m.get_counter("requests") == 2.0


def test_counter_with_labels():
    m = MetricsCollector("svc")
    m.increment("requests", labels={"status": "200"})
    m.increment("requests", labels={"status": "500"})
    assert m.get_counter("requests", {"status": "200"}) == 1.0
    assert m.get_counter("requests", {"status": "500"}) == 1.0


def test_gauge_set():
    m = MetricsCollector("svc")
    m.gauge("memory_mb", 512.0)
    assert m.get_gauge("memory_mb") == 512.0
    m.gauge("memory_mb", 768.0)
    assert m.get_gauge("memory_mb") == 768.0


def test_latency_percentiles():
    m = MetricsCollector("svc")
    for latency in [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]:
        m.record_latency("request.duration", float(latency))
    p50 = m.percentile("request.duration", 0.50)
    p95 = m.percentile("request.duration", 0.95)
    assert p50 is not None
    assert p95 is not None
    assert p95 > p50


def test_empty_histogram_returns_none():
    m = MetricsCollector("svc")
    assert m.percentile("missing", 0.95) is None
