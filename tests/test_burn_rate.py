"""Tests for burn rate alerting."""

import pytest
from src.slo.burn_rate import (
    BurnRateCalculator,
    BurnRateThreshold,
    AlertSeverity,
    DEFAULT_THRESHOLDS,
)


def _calculator(target=0.999, name="api-availability"):
    return BurnRateCalculator(slo_name=name, target=target)


def test_no_alerts_when_burn_rate_normal():
    calc = _calculator()
    # 99.9% good — burn rate ~1.0, below all thresholds
    calc.record_window(window_hours=1.0, good=9990, bad=10)
    alerts = calc.check_alerts(budget_remaining=0.8)
    assert len(alerts) == 0


def test_fast_burn_fires_page_alert():
    calc = _calculator(target=0.999)
    # 14.4x burn rate: error_rate = 14.4 * (1-0.999) = 1.44% bad
    # For 1000 events: ~14 bad events
    calc.record_window(window_hours=1.0, good=856, bad=144)
    alerts = calc.check_alerts(budget_remaining=0.9)
    assert len(alerts) >= 1
    assert alerts[0].severity == AlertSeverity.PAGE
    assert alerts[0].current_rate >= 14.4


def test_slow_burn_fires_page_alert():
    calc = _calculator(target=0.999)
    # 8x burn rate: error_rate = 0.8% (well above 6x threshold)
    calc.record_window(window_hours=6.0, good=9920, bad=80)
    alerts = calc.check_alerts(budget_remaining=0.5)
    assert any(a.threshold.label == "slow-burn-6h" for a in alerts)


def test_long_burn_fires_ticket_alert():
    calc = _calculator(target=0.999)
    # 5x burn rate: error_rate = 0.5% (well above 3x threshold)
    calc.record_window(window_hours=72.0, good=9950, bad=50)
    alerts = calc.check_alerts(budget_remaining=0.3)
    assert any(a.severity == AlertSeverity.TICKET for a in alerts)


def test_page_sorted_before_ticket():
    calc = _calculator(target=0.999)
    # Trigger both fast burn and long burn
    calc.record_window(window_hours=1.0, good=700, bad=300)   # >> 14.4x
    calc.record_window(window_hours=72.0, good=9970, bad=30)  # ~3x
    alerts = calc.check_alerts(budget_remaining=0.2)
    pages = [a for a in alerts if a.severity == AlertSeverity.PAGE]
    tickets = [a for a in alerts if a.severity == AlertSeverity.TICKET]
    if pages and tickets:
        assert alerts.index(pages[0]) < alerts.index(tickets[0])


def test_burn_rate_calculation():
    calc = _calculator(target=0.99)
    # 10% error rate, target=99% → allowed=1% → burn_rate=10
    calc.record_window(window_hours=1.0, good=900, bad=100)
    rate = calc.burn_rate(1.0)
    assert rate == pytest.approx(10.0, rel=0.01)


def test_no_data_returns_no_alerts():
    calc = _calculator()
    alerts = calc.check_alerts()
    assert len(alerts) == 0


def test_alert_str_representation():
    calc = _calculator(target=0.999)
    calc.record_window(window_hours=1.0, good=700, bad=300)
    alerts = calc.check_alerts(budget_remaining=0.5)
    assert len(alerts) > 0
    s = str(alerts[0])
    assert "PAGE" in s
    assert "burn_rate" in s
    assert "exhaustion_in" in s


def test_exhaustion_uses_slo_window_not_alert_window():
    # 14.4x on a 30-day (720h) SLO with full budget: 720 / 14.4 = 50h
    calc = BurnRateCalculator("api", target=0.999, slo_window_days=30)
    calc.record_window(window_hours=1.0, good=9856, bad=144)
    hours = calc.time_to_exhaustion_hours(1.0, budget_remaining=1.0)
    assert hours == pytest.approx(50.0, rel=0.01)


def test_threshold_exactly_met_fires_despite_float_error():
    # 30 bad / 10000 = 0.003; 0.003 / 0.001 evaluates to 2.9999999999999996
    calc = _calculator(target=0.999)
    calc.record_window(window_hours=72.0, good=9970, bad=30)
    alerts = calc.check_alerts(budget_remaining=0.5)
    assert any(a.threshold.label == "long-burn-3d" for a in alerts)
