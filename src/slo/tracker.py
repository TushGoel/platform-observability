"""
SLO (Service Level Objective) tracker.

Production pattern: define what "good" looks like for your service,
measure it continuously, and alert before you breach your error budget.

SLO = what you promise.  SLI = what you measure.  Error budget = how much
you're allowed to fail before the SLO is breached.
"""

from dataclasses import dataclass, field
from typing import Optional
from enum import Enum


class SLOStatus(str, Enum):
    HEALTHY = "healthy"        # error budget > 50% remaining
    WARNING = "warning"        # error budget 10–50% remaining
    CRITICAL = "critical"      # error budget < 10% remaining
    BREACHED = "breached"      # SLO violated


@dataclass
class SLODefinition:
    name: str
    target: float              # e.g. 0.999 = 99.9% availability
    window_days: int = 30      # rolling window
    description: str = ""


@dataclass
class SLOWindow:
    definition: SLODefinition
    good_events: int = 0
    total_events: int = 0

    @property
    def sli(self) -> float:
        """Current measured SLI value."""
        if self.total_events == 0:
            return 1.0
        return self.good_events / self.total_events

    @property
    def error_budget_total(self) -> float:
        """Total allowed bad events for the window."""
        return (1 - self.definition.target) * self.total_events

    @property
    def error_budget_consumed(self) -> float:
        bad_events = self.total_events - self.good_events
        if self.error_budget_total == 0:
            return 0.0
        return bad_events / self.error_budget_total

    @property
    def error_budget_remaining(self) -> float:
        return max(0.0, 1.0 - self.error_budget_consumed)

    @property
    def status(self) -> SLOStatus:
        remaining = self.error_budget_remaining
        if self.sli < self.definition.target:
            return SLOStatus.BREACHED
        if remaining < 0.10:
            return SLOStatus.CRITICAL
        if remaining < 0.50:
            return SLOStatus.WARNING
        return SLOStatus.HEALTHY

    def __str__(self) -> str:
        return (
            f"SLO[{self.definition.name}] "
            f"SLI={self.sli:.4f} target={self.definition.target:.4f} | "
            f"budget_remaining={self.error_budget_remaining:.1%} | "
            f"status={self.status.value.upper()}"
        )


class SLOTracker:
    """
    Tracks SLOs across multiple services and windows.

    Usage:
        tracker = SLOTracker()
        tracker.define(SLODefinition("api-availability", target=0.999))
        tracker.record("api-availability", good=True)
        print(tracker.report("api-availability"))
    """

    def __init__(self) -> None:
        self._windows: dict[str, SLOWindow] = {}

    def define(self, slo: SLODefinition) -> None:
        self._windows[slo.name] = SLOWindow(definition=slo)

    def record(self, slo_name: str, good: bool, count: int = 1) -> None:
        window = self._windows.get(slo_name)
        if not window:
            raise KeyError(f"SLO '{slo_name}' not defined. Call define() first.")
        window.total_events += count
        if good:
            window.good_events += count

    def get_window(self, slo_name: str) -> SLOWindow:
        return self._windows[slo_name]

    def report(self, slo_name: Optional[str] = None) -> str:
        if slo_name:
            return str(self._windows[slo_name])
        return "\n".join(str(w) for w in self._windows.values())

    def breached_slos(self) -> list[str]:
        return [name for name, w in self._windows.items() if w.status == SLOStatus.BREACHED]

    def critical_slos(self) -> list[str]:
        return [
            name for name, w in self._windows.items()
            if w.status in (SLOStatus.CRITICAL, SLOStatus.BREACHED)
        ]
