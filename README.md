# platform-observability

![CI](https://github.com/TushGoel/platform-observability/actions/workflows/ci.yml/badge.svg)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![Tests](https://img.shields.io/badge/tests-35%20passing-brightgreen)
![License](https://img.shields.io/badge/license-MIT-green)

Observability patterns in pure Python: event-based SLO/error-budget tracking, burn-rate alert thresholds, in-memory tracing and labelled metrics with nearest-rank percentiles.

Three primitives — metrics, traces, and SLOs — plus a maintenance-window alarm suppressor. No runtime dependencies.

---

## The Problem → Solution → Impact

| | |
|---|---|
| **Problem** | Teams add ad-hoc logging and one-off dashboards. There's no consistent definition of "healthy." Incidents are discovered by users before engineers. Error budgets are undefined so teams don't know when to slow down and focus on reliability. |
| **Solution** | Three composable observability primitives: SLO tracking with error budget consumption, distributed tracing with context propagation, and metrics with percentile calculations. |
| **Result** | An explicit definition of service health (SLO status from error budget remaining), burn-rate alerts that fire before the SLO is breached, and traces that group nested spans under one trace ID. |

---

## System Design

```mermaid
graph TD
    A[Your service code] --> B[MetricsCollector<br/>counters · gauges · histograms<br/>p50/p95/p99 latency]
    A --> C[Tracer<br/>spans · context propagation<br/>trace ID shared by nested spans]
    A --> D[SLOTracker<br/>SLI measurement · error budget<br/>HEALTHY/WARNING/CRITICAL/BREACHED]

    D --> E{Error Budget Status}
    E -->|budget remaining >= 50%| F[✅ HEALTHY — ship fast]
    E -->|10–50% remaining| G[⚠️ WARNING — slow down]
    E -->|< 10% remaining| H[🚨 CRITICAL — freeze features]
    E -->|SLI < target| I[❌ BREACHED — incident]

    D -.->|budget_remaining<br/>passed by caller| BR
    A --> BR[BurnRateCalculator<br/>per-window counts · 14.4x · 6x · 3x]
    BR -->|rate >= 14.4x in 1h| PAGE1[🚨 PAGE — 30d budget gone in ~2 days]
    BR -->|rate >= 6x in 6h| PAGE2[🚨 PAGE — 30d budget gone in ~5 days]
    BR -->|rate >= 3x in 3d| TICKET[📋 TICKET — 30d budget gone in ~10 days]

    A --> AS[AlarmSuppressor<br/>maintenance windows · suppressed alarms logged]
```

`SLOTracker` and `BurnRateCalculator` are not connected in code: the caller records window counts on the calculator and passes `budget_remaining` (for example from `SLOTracker.get_window(...).error_budget_remaining`) to `check_alerts()`. `AlarmSuppressor` is a separate component.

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

# Record good/bad events as requests come in (count defaults to 1)
tracker.record("api-availability", good=True, count=1999)  # successful requests
tracker.record("api-availability", good=False, count=1)    # failed request

window = tracker.get_window("api-availability")
print(f"SLI: {window.sli:.4f}")
print(f"Error budget remaining: {window.error_budget_remaining:.1%}")
print(f"Status: {window.status.value}")
# SLI: 0.9995
# Error budget remaining: 50.0%
# Status: healthy
```

Counts are cumulative since `define()`. `window_days` is recorded on the definition but not enforced: there is no rolling window, so old events are never dropped. Exactly 50.0% remaining is still `healthy`; `WARNING` starts below 50%.

**Why error budgets matter:** An SLO without an error budget is just a number. The error budget tells you *how much* you can fail before breaching. When it's burning fast, that's the signal to stop shipping features and focus on reliability.

### 2. Burn Rate Alerting (thresholds based on the Google SRE Workbook)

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
# [PAGE] api-availability burn_rate=15.0x (threshold=14.4x, window=fast-burn-1h) budget_remaining=45.0% exhaustion_in=21.6h
# [PAGE] api-availability burn_rate=8.0x (threshold=6.0x, window=slow-burn-6h) budget_remaining=45.0% exhaustion_in=40.5h
# [TICKET] api-availability burn_rate=3.0x (threshold=3.0x, window=long-burn-3d) budget_remaining=45.0% exhaustion_in=108.0h
```

`exhaustion_in` is `budget_remaining × SLO window / burn rate`. The SLO window defaults to 30 days; set it with `BurnRateCalculator(..., slo_window_days=...)`.

**Why burn rate matters:** An SLO with only HEALTHY/BREACHED states is a lagging indicator — you only know when it's already too late. Burn rate is a *leading* indicator: it tells you the budget is exhausting *fast enough to page someone* before the SLO is actually breached.

| Window | Rate | Severity | Meaning (30-day SLO window) |
|--------|------|----------|---------|
| 1h | ≥ 14.4x | PAGE | Budget gone in ~2 days (2% per hour) |
| 6h | ≥ 6.0x | PAGE | Budget gone in ~5 days |
| 3d | ≥ 3.0x | TICKET | Budget gone in ~10 days |

Each threshold is checked against a single window. The SRE Workbook pairs each long window with a short confirmation window (1h + 5m, 6h + 30m, 3d + 6h); that pairing is not implemented here.

### 3. Distributed Tracing

```python
from src.tracing import Tracer

tracer = Tracer(service_name="deployment-service")

# Trace a multi-step operation
with tracer.start_span("process_deployment") as root:
    root.set_attribute("deployment_id", "d-abc123")
    root.set_attribute("environment", "staging")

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
# [27228408] deployment-service/validate (0.0ms)
# [27228408] deployment-service/execute (0.0ms)
# [27228408] deployment-service/process_deployment (0.0ms)
```

Output from a run with no-op `validate_deployment`/`execute_deployment`; the trace ID and durations differ per run. Spans are stored when they close, so children appear before their parent. Each top-level span starts a new trace unless you call `tracer.new_trace()` first (then top-level spans share that trace until the next `new_trace()`) or pass `trace_id=` explicitly. To continue a trace from another service, pass its trace ID as `start_span(..., trace_id=...)`; there is no header inject/extract.

### 4. Metrics with Latency Percentiles

```python
from src.metrics import MetricsCollector

metrics = MetricsCollector(namespace="deployment-service")

# Counters
metrics.increment("deployments.total", labels={"env": "staging", "status": "success"})
metrics.increment("deployments.total", labels={"env": "staging", "status": "failure"})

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
│   │   └── burn_rate.py    # BurnRateCalculator, per-window thresholds (PAGE/TICKET)
│   ├── metrics/
│   │   └── collector.py    # Counters, gauges, histograms, percentiles
│   ├── tracing/
│   │   └── span.py         # Span, Tracer, context propagation
│   └── alerting/
│       └── alarm_suppressor.py  # AlarmSuppressor, maintenance windows
├── tests/
│   ├── test_burn_rate.py   # burn rates, page/ticket severity, exhaustion time
│   ├── test_slo.py         # healthy, breached, critical, error budget
│   ├── test_metrics.py     # counters, gauges, labels, percentiles
│   ├── test_tracing.py     # duration, errors, propagation, attributes, trace boundaries
│   └── test_alarm_suppressor.py  # windows, suppression, expiry
├── pyproject.toml
├── LICENSE
└── .github/workflows/ci.yml
```

---

## Integration Sketches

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
# src.tracing is modelled on OpenTelemetry span/context concepts; moving to the
# OTel SDK means changing start_span calls to start_as_current_span.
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

The 14.4× (1 hour) and 6× (6 hours) page thresholds follow the Google SRE Workbook, chapter 5 "Alerting on SLOs" (Table 5-8), where they correspond to spending 2% and 5% of a 30-day budget. The Workbook's ticket threshold is 1× over 3 days (10% of the budget); the 3× over 3 days used here is this library's choice.

For a 30-day error budget:
- **14.4×** means the budget exhausts in 30 / 14.4 = **~2 days** (2% of the budget per hour) — page
- **6×** means exhaustion in 30 / 6 = **5 days** — page
- **3×** means exhaustion in 30 / 3 = **10 days** — ticket

The Workbook also pairs each long window with a short confirmation window (1h + 5m, 6h + 30m) so an alert stops firing soon after the errors stop. This library checks the long window only.

**Why not alert on SLI directly?** An SLI below target means you've already breached. Burn rate is a leading indicator — it tells you the breach is *imminent* while you still have budget to spend on prevention.

---

### 2. Why error budget instead of just uptime percentage

"99.9% uptime" is a lagging number — it tells you what happened. Error budget tells you how much more you can fail.

```
Error budget = (1 - SLO target) × window_events
Consumed     = bad_events / error_budget
```

When budget is at 50%, engineers can still ship features. When it's at 5%, the correct engineering decision is to pause features and focus on reliability. The budget makes that decision explicit and data-driven, not political.

---

### 3. Single-window vs multi-window SLO tracking

This implementation keeps one cumulative count per SLO (events since `define()`; `window_days` is not enforced). Multi-window SLOs (e.g., 1h + 24h + 30d simultaneously) give a richer view but require more storage and more nuanced alerting logic.

**When to add multi-window tracking:**
- You need to detect both transient spikes (1h window) and slow degradation trends (30d window) independently
- Your SLO window is 30 days but you want early warning at 7 days
- Different stakeholders need different reporting cadences

The `BurnRateCalculator` already supports multiple time windows via `record_window()` — extending `SLOTracker` to maintain parallel windows follows the same pattern.

---

### 4. Why not use a monitoring platform directly (Prometheus, CloudWatch)?

This is a **pattern library**, not a replacement for a monitoring platform. It models the calculation logic — the SLO math, error budget state machine, and burn rate thresholds — in pure Python with zero dependencies.

**What this is for:** Understanding, testing, and embedding the logic in your own services before integrating with your monitoring stack.

**Integration:** push the SLI events to CloudWatch custom metrics or Prometheus, and define the burn rate calculations as alarms or alerting rules there.

---

## Part of the Agentic Infrastructure Stack

| Repo | What it is |
|------|-----------|
| **[production-mcp-server](https://github.com/TushGoel/production-mcp-server)** | Identity, Cedar policy, single-use approvals and a hash-chained audit log around MCP tool calls (Python) |
| **[agent-eval-framework](https://github.com/TushGoel/agent-eval-framework)** | Agent evaluation: accuracy, baseline regression checks, CI gate (Python) |
| **[agent-observability](https://github.com/TushGoel/agent-observability)** | Per-run record of model calls, tool calls, eval scores and estimated cost (Python) |
| **[agent-sop-framework](https://github.com/TushGoel/agent-sop-framework)** | Define and run Standard Operating Procedures for AI agents (Python) |
| **[llm-orchestration](https://github.com/TushGoel/llm-orchestration)** | LLM gateway: failover and round-robin routing, similarity cache, RAG injection (Python) |
| **[rag-patterns](https://github.com/TushGoel/rag-patterns)** | Retrieval: multimodal ingestion, chunking, hybrid search, role-filtered retrieval, evaluation (Python) |
| **[iam-policy-scanner](https://github.com/TushGoel/iam-policy-scanner)** | Scanner that flags over-permissive IAM policies, with SARIF output (Go) |
| **[platform-observability](https://github.com/TushGoel/platform-observability)** | ← You are here: SLO and error-budget tracking, burn-rate alerts, tracing and metrics (Python) |
| **[kafka-patterns](https://github.com/TushGoel/kafka-patterns)** | Kafka producer and consumer patterns and LLM inference telemetry, with simulated clients (Python, Go) |
| **[terraform-patterns](https://github.com/TushGoel/terraform-patterns)** | Terraform modules, remote state with locking, CI/CD gates with production approval |
| **[workflow-orchestration-patterns](https://github.com/TushGoel/workflow-orchestration-patterns)** | CDK stack (Step Functions, SQS, Lambda, DynamoDB) and Python resilience primitives (TypeScript, Python) |

---

## License

MIT
