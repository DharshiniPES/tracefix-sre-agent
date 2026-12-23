"""Realistic microservice dependency graph, outage scenarios, and SRE runbooks."""

from __future__ import annotations

from typing import Any

import numpy as np

# Directed dependency graph: caller -> list of downstream dependencies
SERVICE_GRAPH: dict[str, list[str]] = {
    "api-gateway": ["auth-svc", "order-svc", "search-svc"],
    "order-svc": ["billing-svc", "inventory-svc", "redis-cache"],
    "billing-svc": ["postgres-db"],
    "inventory-svc": ["postgres-db", "redis-cache"],
    "search-svc": ["redis-cache", "catalog-db"],
    "auth-svc": ["redis-cache"],
    "postgres-db": [],
    "redis-cache": [],
    "catalog-db": [],
}

RUNBOOKS: list[dict[str, Any]] = [
    {
        "id": "RB-DB-POOL",
        "title": "PostgreSQL Connection Pool Exhaustion",
        "keywords": ["connection", "pool", "exhausted", "too many clients", "pgbouncer", "postgres", "timeout"],
        "risk_tier": "MEDIUM",
        "actions": [
            "kubectl scale deployment billing-svc --replicas=4",
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE state='idle in transaction' AND now() - state_change > interval '5 minutes';",
            "Increase PgBouncer max_client_conn from 200 to 500 and deploy config.",
        ],
    },
    {
        "id": "RB-CANARY-ROLLBACK",
        "title": "Bad Canary Deploy Regression",
        "keywords": ["canary", "nullpointer", "keyerror", "500", "release", "v2.4", "deploy", "regression"],
        "risk_tier": "LOW",
        "actions": [
            "kubectl rollout undo deployment/{service}",
            "Shift traffic weight back to stable version (100% v2.3).",
            "Freeze CI/CD promotion pipeline until failing integration test is resolved.",
        ],
    },
    {
        "id": "RB-OOM-LEAK",
        "title": "Memory Leak / OOMKilled Crash Loop",
        "keywords": ["oomkilled", "out of memory", "heap", "gc overhead", "memory", "crashloop"],
        "risk_tier": "MEDIUM",
        "actions": [
            "Trigger rolling restart: kubectl rollout restart deployment/{service}",
            "Capture heap dump from last surviving pod before eviction.",
            "Temporarily raise container memory limit +50% while patching leak.",
        ],
    },
    {
        "id": "RB-REDIS-STAMPEDE",
        "title": "Redis Cache Stampede / Eviction Storm",
        "keywords": ["redis", "cache miss", "eviction", "oom", "maxmemory", "stampede", "ttl"],
        "risk_tier": "LOW",
        "actions": [
            "Enable request coalescing / singleflight lock on hot cache keys.",
            "Apply randomized TTL jitter (±15%) to prevent synchronized expiration.",
            "Scale Redis read replica count and temporarily increase maxmemory-policy to allkeys-lfu.",
        ],
    },
    {
        "id": "RB-DNS-FAIL",
        "title": "CoreDNS Lookup Timeout Cascade",
        "keywords": ["dns", "nxdomain", "servfail", "coredns", "name resolution", "sockettimeout"],
        "risk_tier": "HIGH",
        "actions": [
            "Restart CoreDNS pods: kubectl rollout restart deployment/coredns -n kube-system",
            "Enable NodeLocal DNSCache to bypass conntrack UDP race conditions.",
            "Verify upstream resolver health and latency metrics.",
        ],
    },
    {
        "id": "RB-RETRY-STORM",
        "title": "Downstream Timeout & Retry Storm",
        "keywords": ["retry", "circuit breaker", "backoff", "429", "throttled", "saturated", "queue full"],
        "risk_tier": "LOW",
        "actions": [
            "Trip circuit breaker on upstream caller to shed excess retry load.",
            "Enforce exponential backoff with full jitter and retry budget <= 10%.",
            "Drain dead-letter queue gradually after p95 latency recovers.",
        ],
    },
]


def _make_metric_series(rng: np.random.Generator, base_lat: float, base_err: float, spike_lat: float, spike_err: float, spike_start: int = 20, length: int = 35) -> dict[str, list[float]]:
    lat = rng.normal(base_lat, base_lat * 0.08, length)
    err = np.clip(rng.normal(base_err, 0.002, length), 0.0, 1.0)
    if spike_lat > base_lat:
        lat[spike_start:] += rng.normal(spike_lat - base_lat, base_lat * 0.12, length - spike_start)
        err[spike_start:] = np.clip(err[spike_start:] + rng.normal(spike_err - base_err, 0.01, length - spike_start), 0.0, 1.0)
    return {
        "latency_ms": [round(float(x), 2) for x in lat],
        "error_rate": [round(float(x), 4) for x in err],
    }


def generate_scenarios(seed: int = 42) -> list[dict[str, Any]]:
    rng = np.random.default_rng(seed)
    specs = [
        {
            "id": "INC-101",
            "name": "Postgres Pool Exhaustion",
            "root_service": "postgres-db",
            "affected": ["postgres-db", "billing-svc", "order-svc", "api-gateway"],
            "expected_runbook": "RB-DB-POOL",
            "logs": {
                "postgres-db": ["ERROR FATAL: sorry, too many clients already; connection pool exhausted", "WARN idle in transaction sessions: 198/200"],
                "billing-svc": ["ERROR timeout waiting for postgres connection pool", "ERROR HTTP 503 checkout failed"],
                "order-svc": ["ERROR upstream billing-svc timeout 5000ms"],
                "api-gateway": ["WARN 502 bad gateway on /api/v1/orders"],
            },
        },
        {
            "id": "INC-102",
            "name": "Bad Canary Deploy on auth-svc",
            "root_service": "auth-svc",
            "affected": ["auth-svc", "api-gateway"],
            "expected_runbook": "RB-CANARY-ROLLBACK",
            "logs": {
                "auth-svc": ["ERROR KeyError 'tenant_id' in canary release v2.4.1 deploy", "ERROR HTTP 500 regression on /token/verify"],
                "api-gateway": ["ERROR upstream auth-svc returned 500"],
            },
        },
        {
            "id": "INC-103",
            "name": "Memory Leak OOMKilled on search-svc",
            "root_service": "search-svc",
            "affected": ["search-svc", "api-gateway"],
            "expected_runbook": "RB-OOM-LEAK",
            "logs": {
                "search-svc": ["ERROR container search-svc OOMKilled heap usage 99.4% out of memory", "WARN GC overhead limit exceeded crashloop"],
                "api-gateway": ["ERROR search-svc connection reset"],
            },
        },
        {
            "id": "INC-104",
            "name": "Redis Cache Stampede",
            "root_service": "redis-cache",
            "affected": ["redis-cache", "inventory-svc", "order-svc", "api-gateway"],
            "expected_runbook": "RB-REDIS-STAMPEDE",
            "logs": {
                "redis-cache": ["ERROR maxmemory reached eviction storm ttl expired stampede", "WARN cache miss rate spiked to 92%"],
                "inventory-svc": ["WARN redis-cache miss forcing cold db reads"],
                "order-svc": ["WARN latency spike waiting on inventory-svc"],
                "api-gateway": ["WARN elevated p95 latency"],
            },
        },
        {
            "id": "INC-105",
            "name": "CoreDNS Lookup Timeout",
            "root_service": "catalog-db",
            "affected": ["catalog-db", "search-svc", "api-gateway"],
            "expected_runbook": "RB-DNS-FAIL",
            "logs": {
                "catalog-db": ["ERROR dns SERVFAIL name resolution sockettimeout coredns", "ERROR nxdomain resolving replica endpoint"],
                "search-svc": ["ERROR catalog-db lookup timeout"],
                "api-gateway": ["ERROR search-svc 504 timeout"],
            },
        },
        {
            "id": "INC-106",
            "name": "Cascading Retry Storm on inventory-svc",
            "root_service": "inventory-svc",
            "affected": ["inventory-svc", "order-svc", "api-gateway"],
            "expected_runbook": "RB-RETRY-STORM",
            "logs": {
                "inventory-svc": ["ERROR HTTP 429 throttled queue full retry storm saturated", "WARN circuit breaker still closed missing backoff"],
                "order-svc": ["WARN retrying inventory-svc request attempt 5/5"],
                "api-gateway": ["WARN request queue growing"],
            },
        },
    ]

    scenarios: list[dict[str, Any]] = []
    for sp in specs:
        metrics: dict[str, dict[str, list[float]]] = {}
        for svc in SERVICE_GRAPH:
            if svc == sp["root_service"]:
                metrics[svc] = _make_metric_series(rng, 35.0, 0.004, 340.0, 0.32, spike_start=18)
            elif svc in sp["affected"]:
                metrics[svc] = _make_metric_series(rng, 45.0, 0.005, 220.0, 0.16, spike_start=20)
            else:
                metrics[svc] = _make_metric_series(rng, 38.0, 0.004, 38.0, 0.004)
        scenarios.append({**sp, "metrics": metrics})
    return scenarios
