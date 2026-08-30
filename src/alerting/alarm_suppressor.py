"""
Alarm suppressor — silence alerts during planned maintenance windows.

Problem: during deployments and migrations, services are intentionally
degraded. Without alarm suppression, oncall is paged for expected behavior.
At high deployment volume (30-40/week), this creates alert fatigue that
causes engineers to ignore real incidents.

The suppressor maintains a list of active maintenance windows. When an
alarm fires, the suppressor checks whether it falls within a window for
that service. Suppressed alarms are logged (not silently dropped) so there
is a complete audit trail.

In production: integrate with CloudWatch composite alarms or SNS filter
policies to gate alarm delivery at the infrastructure level.

Usage:
    suppressor = AlarmSuppressor()

    # Register a maintenance window before starting a deployment
    window_id = suppressor.open_window(
        service="dashboard-cicd",
        reason="Planned deployment d-abc123",
        duration_minutes=30,
    )

    # During the window, alarms are suppressed
    result = suppressor.check("dashboard-cicd", alarm_name="DeploymentErrorRate")
    # result.suppressed == True

    # After deployment completes, close the window
    suppressor.close_window(window_id)
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class MaintenanceWindow:
    window_id: str
    service: str
    reason: str
    opened_at: float = field(default_factory=time.monotonic)
    duration_seconds: float = 1800.0   # 30 min default
    closed_at: Optional[float] = None

    @property
    def is_active(self) -> bool:
        if self.closed_at is not None:
            return False
        return (time.monotonic() - self.opened_at) < self.duration_seconds

    @property
    def remaining_seconds(self) -> float:
        if not self.is_active:
            return 0.0
        return self.duration_seconds - (time.monotonic() - self.opened_at)

    def __str__(self) -> str:
        status = "ACTIVE" if self.is_active else "CLOSED"
        return f"MaintenanceWindow[{status}] {self.service} — {self.reason}"


@dataclass
class SuppressedAlarm:
    alarm_name: str
    service: str
    window_id: str
    suppressed_at: float = field(default_factory=time.monotonic)
    reason: str = ""


class AlarmSuppressor:
    """
    Suppresses alarms during registered maintenance windows.

    An alarm is suppressed if:
    1. There is an active maintenance window for the alarm's service, AND
    2. The window has not expired (time-based) AND has not been explicitly closed

    Suppressed alarms are logged with their window ID — never silently dropped.
    """

    def __init__(self) -> None:
        self._windows: dict[str, MaintenanceWindow] = {}
        self._suppressed: list[SuppressedAlarm] = []

    def open_window(
        self,
        service: str,
        reason: str,
        duration_minutes: float = 30.0,
    ) -> str:
        """
        Open a maintenance window for a service.
        Returns window_id — pass to close_window() when maintenance ends.
        """
        window_id = str(uuid.uuid4())[:8]
        self._windows[window_id] = MaintenanceWindow(
            window_id=window_id,
            service=service,
            reason=reason,
            duration_seconds=duration_minutes * 60,
        )
        return window_id

    def close_window(self, window_id: str) -> None:
        """Explicitly close a maintenance window before it expires."""
        window = self._windows.get(window_id)
        if window:
            window.closed_at = time.monotonic()

    def check(self, service: str, alarm_name: str) -> "CheckResult":
        """
        Check whether an alarm should be suppressed.

        Returns CheckResult with suppressed=True if a maintenance window
        is active for this service.
        """
        active_window = self._find_active_window(service)
        if active_window:
            suppressed = SuppressedAlarm(
                alarm_name=alarm_name,
                service=service,
                window_id=active_window.window_id,
                reason=active_window.reason,
            )
            self._suppressed.append(suppressed)
            return CheckResult(
                alarm_name=alarm_name,
                service=service,
                suppressed=True,
                window=active_window,
            )

        return CheckResult(alarm_name=alarm_name, service=service, suppressed=False)

    def active_windows(self) -> list[MaintenanceWindow]:
        return [w for w in self._windows.values() if w.is_active]

    def suppressed_count(self) -> int:
        return len(self._suppressed)

    def suppressed_alarms(self) -> list[SuppressedAlarm]:
        return list(self._suppressed)

    def _find_active_window(self, service: str) -> Optional[MaintenanceWindow]:
        for window in self._windows.values():
            if window.service == service and window.is_active:
                return window
        return None


@dataclass
class CheckResult:
    alarm_name: str
    service: str
    suppressed: bool
    window: Optional[MaintenanceWindow] = None

    def __str__(self) -> str:
        if self.suppressed and self.window:
            return f"SUPPRESSED {self.alarm_name} ({self.service}) — {self.window.reason}"
        return f"FIRE {self.alarm_name} ({self.service})"
