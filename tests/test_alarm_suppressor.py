"""Tests for alarm suppressor — maintenance window management."""

import time
import pytest
from src.alerting import AlarmSuppressor


def test_alarm_fires_without_window():
    suppressor = AlarmSuppressor()
    result = suppressor.check("api-service", "ErrorRate")
    assert not result.suppressed


def test_alarm_suppressed_during_window():
    suppressor = AlarmSuppressor()
    suppressor.open_window("api-service", reason="Planned deployment", duration_minutes=30)
    result = suppressor.check("api-service", "ErrorRate")
    assert result.suppressed


def test_alarm_fires_for_different_service():
    suppressor = AlarmSuppressor()
    suppressor.open_window("api-service", reason="Maintenance")
    result = suppressor.check("database-service", "ConnectionCount")
    assert not result.suppressed


def test_window_closes_explicitly():
    suppressor = AlarmSuppressor()
    window_id = suppressor.open_window("api-service", reason="Deploy", duration_minutes=30)
    suppressor.close_window(window_id)
    result = suppressor.check("api-service", "ErrorRate")
    assert not result.suppressed


def test_window_expires_by_time():
    suppressor = AlarmSuppressor()
    # 0.01 minute = 0.6 second window
    suppressor.open_window("api-service", reason="Short", duration_minutes=0.001)
    time.sleep(0.1)  # wait for expiry
    result = suppressor.check("api-service", "ErrorRate")
    assert not result.suppressed


def test_suppressed_alarms_are_logged():
    suppressor = AlarmSuppressor()
    suppressor.open_window("api-service", reason="Deploy")
    suppressor.check("api-service", "ErrorRate")
    suppressor.check("api-service", "Latency")
    assert suppressor.suppressed_count() == 2


def test_active_windows_list():
    suppressor = AlarmSuppressor()
    suppressor.open_window("svc-a", reason="A")
    suppressor.open_window("svc-b", reason="B")
    assert len(suppressor.active_windows()) == 2


def test_result_string_representation():
    suppressor = AlarmSuppressor()
    suppressor.open_window("api-service", reason="Maintenance window")
    result = suppressor.check("api-service", "ErrorRate")
    assert "SUPPRESSED" in str(result)
    assert "Maintenance window" in str(result)
