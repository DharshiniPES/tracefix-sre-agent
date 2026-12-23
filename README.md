# TraceFix SRE Agent

Autonomous **4-agent AIOps / Site Reliability Engineering** pipeline that turns raw microservice metrics and logs into **root-cause identification, blast-radius localization, matched remediation runbooks, and verification gates** in under **1 ms**.

## Multi-Agent Pipeline

```text
Metrics + Logs ──▶ [1. Signal Detector]  (MAD Robust Z-score anomaly onset per service)
                         │
                         ▼
                   [2. Causal Triage]    (Dependency-graph leaf-fault traversal: victim vs root cause)
                         │
                         ▼
                   [3. Runbook Matcher]  (Risk-tiered SRE playbooks: K8s, PgBouncer, CoreDNS, Redis)
                         │
                         ▼
                   [4. Verifier Agent]   (Auto-canary vs human approval gate + post-checks + MTTR)
```

## Verified Benchmark Results (6 Multi-Service Outage Scenarios)

Covers PostgreSQL pool exhaustion, bad canary deploy regression, OOMKilled memory leak, Redis cache stampede, CoreDNS timeout cascade, and cascading retry storms across a 9-service dependency graph.

| Metric | Verified Score |
|---|---:|
| Root-Cause Top-1 Accuracy | **100.0%** (6/6) |
| Runbook Match Accuracy | **100.0%** (6/6) |
| Blast-Radius Localization F1 | **0.9762** |
| Avg Estimated MTTR Reduction | **79.0%** |
| Pipeline Latency (`p50`) | **0.883 ms** |

## Quickstart

```bash
pip install -r requirements.txt && pip install -e . --no-deps
pytest -q
uvicorn tracefix.api:app --reload
```

**Endpoints:** `GET /health` · `GET /scenarios` · `POST /investigate/{incident_id}` (e.g., `INC-101`..`INC-106`) · `GET /eval` · Swagger UI at `/docs`.
