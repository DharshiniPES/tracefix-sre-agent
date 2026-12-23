"""Tests for tracefix-sre-agent."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tracefix.agents import evaluate_all_scenarios
from tracefix.api import app


def test_eval_metrics() -> None:
    m = evaluate_all_scenarios()
    assert m["root_cause_top1_accuracy_pct"] == 100.0
    assert m["runbook_match_accuracy_pct"] == 100.0
    assert m["blast_radius_localization_f1"] >= 0.90


def test_api_contract() -> None:
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    assert len(client.get("/scenarios").json()) == 6
    r = client.post("/investigate/INC-101")
    assert r.status_code == 200
    assert r.json()["triage_agent"]["root_service"] == "postgres-db"
    assert r.json()["runbook_agent"]["runbook_id"] == "RB-DB-POOL"
