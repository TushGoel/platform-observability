"""
Burn rate alerting for SLOs.

Burn rate = how fast the error budget is being consumed relative to
the allowed pace. A burn rate of 1.0 means budget depletes exactly
at the end of the SLO window. For a 30-day SLO window, 14.4x = budget
gone in ~2 days (2% of the budget per hour).

Default thresholds (single window each; the 14.4x/1h and 6x/6h page
thresholds follow the Google SRE Workbook, "Alerting on SLOs"; the 3x/3d
ticket threshold is this library's choice — the Workbook uses 1x):
  Fast burn  (1h):  rate >= 14.4x  — page
  Slow burn  (6h):  rate >= 6.0x   — page
  Long burn  (3d):  rate >= 3.0x   — ticket

The Workbook pairs each long window with a short confirmation window
(1h + 5m, 6h + 30m, 3d + 6h). That pairing is not implemented here.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class AlertSeverity(str, Enum):
    PAGE = "page"       # wake someone up now
    TICKET = "ticket"   # create a ticket, handle next business day
    NONE = "none"


@dataclass(frozen=True)
class BurnRateThreshold:
    window_hours: float
    rate: float
    severity: AlertSeverity
    label: str


# Default burn rate thresholds (see module docstring for the source)
DEFAULT_THRESHOLDS = [
    BurnRateThreshold(window_hours=1.0,  rate=14.4, severity=AlertSeverity.PAGE,   label="fast-burn-1h"),
    BurnRateThreshold(window_hours=6.0,  rate=6.0,  severity=AlertSeverity.PAGE,   label="slow-burn-6h"),
    BurnRateThreshold(window_hours=72.0, rate=3.0,  severity=AlertSeverity.TICKET, label="long-burn-3d"),
]


@dataclass
class BurnRateAlert:
    slo_name: str
    threshold: BurnRateThreshold
    current_rate: float
    budget_remaining: float
    time_to_exhaustion_hours: Optional[float]

    @property
    def severity(self) -> AlertSeverity:
        return self.threshold.severity

    def __str__(self) -> str:
        exhaustion = (
            f"{self.time_to_exhaustion_hours:.1f}h"
            if self.time_to_exhaustion_hours is not None
            else "unknown"
        )
        return (
            f"[{self.severity.value.upper()}] {self.slo_name} "
            f"burn_rate={self.current_rate:.1f}x "
            f"(threshold={self.threshold.rate}x, window={self.threshold.label}) "
            f"budget_remaining={self.budget_remaining:.1%} "
            f"exhaustion_in={exhaustion}"
        )


@dataclass
class BurnRateWindow:
    """Tracks error events over a sliding time window."""
    window_hours: float
    good_events: int = 0
    bad_events: int = 0

    @property
    def total_events(self) -> int:
        return self.good_events + self.bad_events

    @property
    def error_rate(self) -> float:
        if self.total_events == 0:
            return 0.0
        return self.bad_events / self.total_events


class BurnRateCalculator:
    """
    Calculates SLO burn rate across multiple time windows and fires
    alerts when thresholds are crossed.

    Usage:
        calc = BurnRateCalculator("api-availability", target=0.999)
        calc.record_window(window_hours=1.0, good=9850, bad=150)
        alerts = calc.check_alerts()
        for alert in alerts:
            print(alert)
    """

    def __init__(
        self,
        slo_name: str,
        target: float,
        thresholds: Optional[list[BurnRateThreshold]] = None,
        slo_window_days: float = 30.0,
    ) -> None:
        self.slo_name = slo_name
        self.target = target
        self.slo_window_hours = slo_window_days * 24
        self.thresholds = thresholds or DEFAULT_THRESHOLDS
        self._windows: dict[float, BurnRateWindow] = {}

    def record_window(self, window_hours: float, good: int, bad: int) -> None:
        """Record observed good/bad event counts for a time window."""
        self._windows[window_hours] = BurnRateWindow(
            window_hours=window_hours,
            good_events=good,
            bad_events=bad,
        )

    def burn_rate(self, window_hours: float) -> Optional[float]:
        """
        Burn rate = observed error rate / allowed error rate.

        Allowed error rate = (1 - SLO target).
        burn_rate=1.0 → consuming budget at exactly the allowed pace.
        burn_rate=14.4 → budget exhausts in 1/14.4 of the SLO window.
        """
        window = self._windows.get(window_hours)
        if window is None or window.total_events == 0:
            return None
        allowed_error_rate = 1.0 - self.target
        if allowed_error_rate == 0:
            return None
        return window.error_rate / allowed_error_rate

    def time_to_exhaustion_hours(self, window_hours: float, budget_remaining: float) -> Optional[float]:
        """Hours until error budget is exhausted at the current burn rate."""
        rate = self.burn_rate(window_hours)
        if rate is None or rate <= 0:
            return None
        # At rate 1.0 the full budget lasts the whole SLO window
        return (budget_remaining * self.slo_window_hours) / rate

    def check_alerts(self, budget_remaining: float = 1.0) -> list[BurnRateAlert]:
        """
        Evaluate all thresholds. Returns firing alerts sorted by severity.

        Args:
            budget_remaining: Current overall error budget remaining (0.0–1.0).
        """
        alerts: list[BurnRateAlert] = []
        for threshold in self.thresholds:
            rate = self.burn_rate(threshold.window_hours)
            if rate is None:
                continue
            # Small tolerance so float error (e.g. 2.9999999 vs 3.0) does not hide an alert
            if rate >= threshold.rate - 1e-9:
                alerts.append(BurnRateAlert(
                    slo_name=self.slo_name,
                    threshold=threshold,
                    current_rate=rate,
                    budget_remaining=budget_remaining,
                    time_to_exhaustion_hours=self.time_to_exhaustion_hours(
                        threshold.window_hours, budget_remaining
                    ),
                ))
        # PAGE before TICKET
        alerts.sort(key=lambda a: (a.severity != AlertSeverity.PAGE, a.current_rate * -1))
        return alerts
