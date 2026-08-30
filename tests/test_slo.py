"""Tests for SLO tracking."""

import pytest
from src.slo import SLODefinition, SLOTracker, SLOStatus


def _tracker_with_slo(target=0.999, name="api"):
    tracker = SLOTracker()
    tracker.define(SLODefinition(name=name, target=target))
    return tracker


def test_healthy_slo():
    tracker = _tracker_with_slo(target=0.99)
    # 10,000 events: 9,999 good, 1 bad → 1% of budget consumed → HEALTHY
    for _ in range(9999):
        tracker.record("api", good=True)
    tracker.record("api", good=False)
    window = tracker.get_window("api")
    assert window.status == SLOStatus.HEALTHY
    assert window.sli >= 0.99


def test_slo_breach_detected():
    tracker = _tracker_with_slo(target=0.999)
    for _ in range(90):
        tracker.record("api", good=True)
    for _ in range(10):  # 10% errors >> 0.1% budget
        tracker.record("api", good=False)
    assert tracker.get_window("api").status == SLOStatus.BREACHED
    assert "api" in tracker.breached_slos()


def test_critical_budget_warning():
    tracker = _tracker_with_slo(target=0.99)
    # Add 1000 events: 985 good, 15 bad
    # Error budget = 1% of 1000 = 10 bad events allowed
    # 15 bad = 150% consumed → BREACHED
    for _ in range(985):
        tracker.record("api", good=True)
    for _ in range(15):
        tracker.record("api", good=False)
    assert tracker.get_window("api").status == SLOStatus.BREACHED


def test_undefined_slo_raises():
    tracker = SLOTracker()
    with pytest.raises(KeyError):
        tracker.record("nonexistent", good=True)


def test_error_budget_remaining():
    tracker = _tracker_with_slo(target=0.99)
    for _ in range(100):
        tracker.record("api", good=True)
    # Zero errors — full budget remaining
    assert tracker.get_window("api").error_budget_remaining == pytest.approx(1.0)
