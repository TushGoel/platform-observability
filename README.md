# platform-observability

![CI](https://github.com/TushGoel/platform-observability/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Tests](https://img.shields.io/badge/tests-31%20passing-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)

Production observability patterns — SLOs/SLIs with error budgets, burn rate alerting, distributed tracing with context propagation, and multi-dimensional metrics with latency percentiles.

Built on the principle: **you cannot improve what you cannot measure.** Every production platform needs three pillars of observability — metrics, traces, and SLOs — implemented consistently across services.

These patterns are designed for platforms where SLO breaches have real customer impact. The system this was built on serves a large multi-tenant customer base and processes a large volume of assets in an ongoing data migration. A burn rate alert firing at 14.4× isn't an abstract metric — it's a signal that a large number of customers are about to notice a problem.

---

## The Problem → Solution → Impact

| | |
|---|---|
| **Problem** | Teams add ad-hoc logging and one-off dashboards. There's no consistent definition of "healthy." Incidents are discovered by users before engineers. Error budgets are undefined so teams don't know when to slow down and focus on reliability. |
| **Solution** | Three composable observability primitives: SLO tracking with error budget consumption, distributed tracing with context propagation, and metrics with percentile calculations. |
| **Impact** | Clear definition of service health. Incidents caught proactively when error budget burns fast. Traces reconstruct the full request path in minutes. Reliability decisions are data-driven. |

---

## System Design

```mermaid
graph TD
    A[Production Service] --> B[MetricsCollector<br/>counters · gauges · histograms<br/>p50/p95/p99 latency]
    A --> C[Tracer<br/>spans · context propagation<br/>trace ID across services]
    A --> D[SLOTracker<br/>SLI measurement · error budget<br/>HEALTHY/WARNING/CRITICAL/BREACHED]

    D --> E{Error Budget Status}
    E -->|budget remaining > 50%| F[✅ HEALTHY — ship fast]
    E -->|10–50% remaining| G[⚠️ WARNING — slow down]
    E -->|< 10% remaining| H[🚨 CRITICAL — freeze features]
    E -->|SLI < target| I[❌ BREACHED — incident]

    D --> BR[BurnRateCalculator<br/>multi-window · 14.4x · 6x · 3x]
    BR -->|rate >= 14.4x in 1h| PAGE1[🚨 PAGE — budget gone in 2h]
    BR -->|rate >= 6x in 6h| PAGE2[🚨 PAGE — budget gone in 1d]
    BR -->|rate >= 3x in 3d| TICKET[📋 TICKET — degraded trend]
```

---

## The Three Pillars

### 1. SLOs with Error Budgets

```python
from src.slo import SLODefinition, SLOTracker

tracker = SLOTracker()
tracker.define(SLODefinition(
    name="api-availability",
    target=0.999,       # 99.9% — allows ~43 min downtime/month
    window_days=30,
))

# Record good/bad events as requests come in
tracker.record("api-availability", good=True)   # successful request
tracker.record("api-availability", good=False)  # failed request

window = tracker.get_window("api-availability")
print(f"SLI: {window.sli:.4f}")
print(f"Error budget remaining: {window.error_budget_remaining:.1%}")
print(f"Status: {window.status.value}")
# SLI: 0.9995
# Error budget remaining: 50.0%
# Status: warning
```

**Why error budgets matter:** An SLO without an error budget is just a number. The error budget tells you *how much* you can fail before breaching. When it's burning fast, that's the signal to stop shipping features and focus on reliability.

### 2. Burn Rate Alerting (Google SRE Book Pattern)

```python
from src.slo import BurnRateCalculator

calc = BurnRateCalculator("api-availability", target=0.999)

# Feed observed event counts for each monitoring window
calc.record_window(window_hours=1.0,  good=9850, bad=150)  # 1-hour window
calc.record_window(window_hours=6.0,  good=9920, bad=80)   # 6-hour window
calc.record_window(window_hours=72.0, good=9970, bad=30)   # 3-day window

alerts = calc.check_alerts(budget_remaining=0.45)
for alert in alerts:
    print(alert)
# [PAGE] api-availability burn_rate=15.0x (threshold=14.4x, window=fast-burn-1h) budget_remaining=45.0% exhaustion_in=2.9h
# [PAGE] api-availability burn_rate=8.0x  (threshold=6.0x,  window=slow-burn-6h) budget_remaining=45.0% exhaustion_in=6.8h
```

**Why burn rate matters:** An SLO with only HEALTHY/BREACHED states is a lagging indicator — you only know when it's already too late. Burn rate is a *leading* indicator: it tells you the budget is exhausting *fast enough to page someone* before the SLO is actually breached.

| Window | Rate | Severity | Meaning |
|--------|------|----------|---------|
| 1h + 5m | ≥ 14.4x | PAGE | Budget gone in ~2 hours |
| 6h + 30m | ≥ 6.0x | PAGE | Budget gone in ~1 day |
| 3d + 6h | ≥ 3.0x | TICKET | Slow degradation trend |

### 3. Distributed Tracing

```python
from src.tracing import Tracer

tracer = Tracer(service_name="deployment-service")

# Trace a multi-step operation
with tracer.start_span("process_deployment") as root:
    root.set_attribute("deployment_id", "d-abc123")
    root.set_attribute("environment", "prod")

    with tracer.start_span("validate") as child:
        # child.context.parent_span_id == root.context.span_id
        # Same trace_id propagated automatically
        validate_deployment(...)

    with tracer.start_span("execute") as child:
        execute_deployment(...)

# Reconstruct the full trace
spans = tracer.get_trace(root.context.trace_id)
for span in spans:
    print(span)
# [abc123de] deployment-service/process_deployment (145.2ms)
# [abc123de] deployment-service/validate (23.1ms)
# [abc123de] deployment-service/execute (118.3ms)
```

### 4. Metrics with Latency Percentiles

```python
from src.metrics import MetricsCollector

metrics = MetricsCollector(namespace="deployment-service")

# Counters
metrics.increment("deployments.total", labels={"env": "prod", "status": "success"})
metrics.increment("deployments.total", labels={"env": "prod", "status": "failure"})

# Gauges (point-in-time values)
metrics.gauge("active_deployments", 12.0)

# Latency histograms
for request in requests:
    metrics.record_latency("deployment.duration", request.latency_ms)

# Compute percentiles
print(f"p50: {metrics.percentile('deployment.duration', 0.50):.0f}ms")
print(f"p95: {metrics.percentile('deployment.duration', 0.95):.0f}ms")
print(f"p99: {metrics.percentile('deployment.duration', 0.99):.0f}ms")
```

---

## Project Structure

```
platform-observability/
├── src/
│   ├── slo/
│   │   ├── tracker.py      # SLODefinition, SLOTracker, error budget calculation
│   │   └── burn_rate.py    # BurnRateCalculator, multi-window alerting (PAGE/TICKET)
│   ├── metrics/
│   │   └── collector.py    # Counters, gauges, histograms, percentiles
│   └── tracing/
│       └── span.py         # Span, Tracer, context propagation
├── tests/
│   ├── test_burn_rate.py   # 8 tests: fast/slow/long burn, page/ticket severity, rate calc
│   ├── test_slo.py         # 5 tests: healthy, breached, critical, error budget
│   ├── test_metrics.py     # 5 tests: counters, gauges, labels, percentiles
│   └── test_tracing.py     # 5 tests: duration, errors, propagation, attributes
└── .github/workflows/ci.yml
```

---

## Production Integration

**CloudWatch (AWS):**
```python
import boto3
cw = boto3.client("cloudwatch")
cw.put_metric_data(
    Namespace="MyService",
    MetricData=[{"MetricName": "RequestLatency", "Value": latency_ms, "Unit": "Milliseconds"}]
)
```

**OpenTelemetry (vendor-neutral):**
```python
from opentelemetry import trace
# Drop-in replacement for src.tracing — same span/context model
tracer = trace.get_tracer("my-service")
```

---

## Running Tests

```bash
pip install pytest
pytest tests/ -v
```

---

## Design Decisions & Trade-offs

### 1. Why burn rate thresholds are 14.4×, 6×, 3× — the math

These numbers come from the Google SRE Book (chapter on alerting on SLOs). They're not arbitrary:

For a 30-day error budget:
- **14.4×** means the budget exhausts in 30 / 14.4 = **~2 hours** — page immediately
- **6×** means exhaustion in 30 / 6 = **5 days** — page within the business day
- **3×** means exhaustion in 30 / 3 = **10 days** — create a ticket this week

The multi-window approach (1h + 5min for fast burn, 6h + 30min for slow burn) adds a confirmation window: a 1-hour spike that recovers doesn't fire an alert, but a sustained 1-hour burn does. The short window catches fast burns quickly; the long window filters noise.

**Why not alert on SLI directly?** An SLI below target means you've already breached. Burn rate is a leading indicator — it tells you the breach is *imminent* while you still have budget to spend on prevention.

---

### 2. Why error budget instead of just uptime percentage

"99.9% uptime" is a lagging number — it tells you what happened. Error budget tells you how much more you can fail.

```
Error budget = (1 - SLO target) × window_events
Consumed     = bad_events / error_budget
```

When budget is at 50%, engineers can still ship features. When it's at 5%, the correct engineering decision is to pause features and focus on reliability. The budget makes that decision explicit and data-driven, not political.

**The operational consequence:** Teams with error budgets make fewer "should we ship?" arguments — the number answers the question.

---

### 3. Single-window vs multi-window SLO tracking

This implementation uses a single rolling window per SLO. Multi-window SLOs (e.g., 1h + 24h + 30d simultaneously) give a richer view but require more storage and more nuanced alerting logic.

**When to add multi-window tracking:**
- You need to detect both transient spikes (1h window) and slow degradation trends (30d window) independently
- Your SLO window is 30 days but you want early warning at 7 days
- Different stakeholders need different reporting cadences

The `BurnRateCalculator` already supports multiple time windows via `record_window()` — extending `SLOTracker` to maintain parallel windows follows the same pattern.

---

### 4. Why not use a monitoring platform directly (Prometheus, CloudWatch)?

This is a **pattern library**, not a replacement for a monitoring platform. It models the calculation logic — the SLO math, error budget state machine, and burn rate thresholds — in pure Python with zero dependencies.

**What this is for:** Understanding, testing, and embedding the logic in your own services before integrating with your monitoring stack.

**Production integration:** Once you understand the pattern, push the SLI events to CloudWatch custom metrics or Prometheus gauges, and define the burn rate calculations as alarms. The math here is exactly what those platforms compute under the hood.

---

## Part of the Agentic Infrastructure Stack

| Repo | What It Is |
|------|-----------|
| **[agentic-ops](https://github.com/TushGoel/agentic-ops)** | Full system design — a large fleet of dashboards and SLO-based alerting in production |
| **[production-mcp-server](https://github.com/TushGoel/production-mcp-server)** | MCP governance layer — audit trails and latency tracking per invocation |
| **[agent-eval-framework](https://github.com/TushGoel/agent-eval-framework)** | Agent quality measurement — accuracy SLOs for LLM agents |
| **[llm-orchestration](https://github.com/TushGoel/llm-orchestration)** | LLM Gateway — per-provider latency and cost observability |
| **[platform-observability](https://github.com/TushGoel/platform-observability)** | ← You are here: SLOs, tracing, metrics primitives |

---

## License

MIT
