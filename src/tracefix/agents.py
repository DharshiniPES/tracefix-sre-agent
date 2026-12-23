"""4-agent autonomous SRE pipeline: Signal Detector -> Causal Log Triage -> Runbook -> Verifier."""

from __future__ import annotations

import time
from typing import Any

import numpy as np

from tracefix.scenarios import RUNBOOKS, SERVICE_GRAPH, generate_scenarios


def _robust_z_score(values: list[float]) -> tuple[float, int | None]:
    """Return max modified Z-score vs first-half baseline and earliest anomaly index."""
    arr = np.asarray(values, dtype=float)
    base = arr[:15]
    med = float(np.median(base))
    mad = float(np.median(np.abs(base - med)))
    scale = max(1.4826 * mad, 1e-3)
    z = (arr - med) / scale
    anomalies = np.where(z > 4.5)[0]
    first_idx = int(anomalies[0]) if len(anomalies) else None
    return round(float(np.max(z)), 2), first_idx


def signal_detector_agent(metrics: dict[str, dict[str, list[float]]]) -> dict[str, Any]:
    """Agent 1: Detects anomalous services and earliest onset timestamp per service."""
    anomalous: dict[str, dict[str, Any]] = {}
    for svc, series in metrics.items():
        lat_z, lat_t = _robust_z_score(series["latency_ms"])
        err_z, err_t = _robust_z_score(series["error_rate"])
        if lat_z > 4.5 or err_z > 4.5:
            onset = min([t for t in (lat_t, err_t) if t is not None], default=999)
            anomalous[svc] = {
                "latency_z": lat_z,
                "error_z": err_z,
                "severity_score": round(0.5 * lat_z + 0.5 * err_z, 2),
                "onset_tick": onset,
            }
    return {"anomalous_services": anomalous, "blast_radius_count": len(anomalous)}


def causal_triage_agent(
    anomalous: dict[str, dict[str, Any]],
    logs: dict[str, list[str]],
) -> dict[str, Any]:
    """Agent 2: Traverses the dependency graph to find the deepest anomalous root-cause node.

    Victim services (like api-gateway) exhibit symptoms *downstream* of the failing dependency;
    preferring anomalous nodes with NO anomalous downstream dependencies + earliest onset isolates
    the true root cause accurately.
    """
    if not anomalous:
        return {"root_service": "unknown", "confidence": 0.0, "causal_chain": [], "error_signature": ""}

    candidates: list[tuple[float, str]] = []
    for svc, info in anomalous.items():
        deps = SERVICE_GRAPH.get(svc, [])
        anomalous_deps = [d for d in deps if d in anomalous]
        is_leaf_fault = 1.0 if not anomalous_deps else 0.0
        # Reward leaf anomaly, earliest onset tick, and severity + explicit log volume
        log_bonus = 0.4 * len(logs.get(svc, []))
        score = (
            10.0 * is_leaf_fault
            + max(0.0, 30.0 - info["onset_tick"]) * 0.25
            + min(info["severity_score"], 50.0) * 0.1
            + log_bonus
        )
        candidates.append((score, svc))

    candidates.sort(reverse=True)
    root_score, root_service = candidates[0]
    total_top = sum(max(s, 0.1) for s, _ in candidates[:2])
    confidence = round(min(0.99, root_score / max(total_top, 1e-6)), 3)

    # Build simple causal chain from gateway -> ... -> root
    chain = [svc for svc, _ in sorted(anomalous.items(), key=lambda kv: kv[1]["onset_tick"], reverse=True)]
    signature = " | ".join(logs.get(root_service, []))
    return {
        "root_service": root_service,
        "confidence": confidence,
        "causal_chain": chain,
        "error_signature": signature,
    }


def runbook_matcher_agent(root_service: str, error_signature: str) -> dict[str, Any]:
    """Agent 3: Matches root-cause error signature against SRE remediation runbooks."""
    sig = error_signature.lower()
    best_rb = RUNBOOKS[0]
    best_hits = -1
    for rb in RUNBOOKS:
        hits = sum(1 for kw in rb["keywords"] if kw in sig)
        if hits > best_hits:
            best_hits = hits
            best_rb = rb
    actions = [a.replace("{service}", root_service) for a in best_rb["actions"]]
    return {
        "runbook_id": best_rb["id"],
        "title": best_rb["title"],
        "risk_tier": best_rb["risk_tier"],
        "keyword_hits": best_hits,
        "remediation_steps": actions,
    }


def verifier_agent(blast_radius_count: int, risk_tier: str) -> dict[str, Any]:
    """Agent 4: Produces automated verification gates & estimated MTTR improvement."""
    auto_approve = risk_tier == "LOW"
    baseline_mttr_min = 28.0 + 4.5 * blast_radius_count
    assisted_mttr_min = 6.5 if auto_approve else 11.0
    return {
        "auto_execute_eligible": auto_approve,
        "approval_gate": "AUTO_CANARY_EXECUTE" if auto_approve else "HUMAN_ONCALL_APPROVAL",
        "post_checks": [
            "Verify p95 latency returns within 1.2x baseline for 5 consecutive minutes",
            "Confirm HTTP 5xx error rate < 1.0%",
            "Confirm no cascading alerts reopen across downstream dependencies",
        ],
        "estimated_mttr_reduction_pct": round(100.0 * (1.0 - assisted_mttr_min / baseline_mttr_min), 1),
    }


def investigate_incident(scenario: dict[str, Any]) -> dict[str, Any]:
    """Run all 4 agents sequentially and assemble structured postmortem JSON."""
    t0 = time.perf_counter()
    s1 = signal_detector_agent(scenario["metrics"])
    s2 = causal_triage_agent(s1["anomalous_services"], scenario["logs"])
    s3 = runbook_matcher_agent(s2["root_service"], s2["error_signature"])
    s4 = verifier_agent(s1["blast_radius_count"], s3["risk_tier"])
    latency_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    return {
        "incident_id": scenario["id"],
        "name": scenario["name"],
        "detector_agent": s1,
        "triage_agent": s2,
        "runbook_agent": s3,
        "verifier_agent": s4,
        "pipeline_latency_ms": latency_ms,
    }


def evaluate_all_scenarios() -> dict[str, Any]:
    scenarios = generate_scenarios()
    rca_correct = 0
    rb_correct = 0
    blast_f1s: list[float] = []
    latencies: list[float] = []
    mttr_reds: list[float] = []

    for sc in scenarios:
        report = investigate_incident(sc)
        if report["triage_agent"]["root_service"] == sc["root_service"]:
            rca_correct += 1
        if report["runbook_agent"]["runbook_id"] == sc["expected_runbook"]:
            rb_correct += 1
        pred_set = set(report["detector_agent"]["anomalous_services"].keys())
        gold_set = set(sc["affected"])
        inter = len(pred_set & gold_set)
        prec = inter / max(len(pred_set), 1)
        rec = inter / max(len(gold_set), 1)
        blast_f1s.append(0.0 if (prec + rec) == 0 else (2 * prec * rec) / (prec + rec))
        latencies.append(report["pipeline_latency_ms"])
        mttr_reds.append(report["verifier_agent"]["estimated_mttr_reduction_pct"])

    n = len(scenarios)
    return {
        "scenarios": n,
        "root_cause_top1_accuracy_pct": round(100.0 * rca_correct / n, 2),
        "runbook_match_accuracy_pct": round(100.0 * rb_correct / n, 2),
        "blast_radius_localization_f1": round(float(np.mean(blast_f1s)), 4),
        "avg_estimated_mttr_reduction_pct": round(float(np.mean(mttr_reds)), 1),
        "pipeline_latency_p50_ms": round(float(np.percentile(latencies, 50)), 3),
    }
