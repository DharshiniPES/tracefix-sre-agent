"""FastAPI serving layer for TraceFix SRE Agent."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException

from tracefix.agents import evaluate_all_scenarios, investigate_incident
from tracefix.scenarios import generate_scenarios

app = FastAPI(title="TraceFix SRE Agent API", version="1.0.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/scenarios")
def list_scenarios() -> list[dict[str, str]]:
    return [{"id": s["id"], "name": s["name"], "root_service": s["root_service"]} for s in generate_scenarios()]


@app.post("/investigate/{incident_id}")
def investigate(incident_id: str) -> dict[str, Any]:
    for s in generate_scenarios():
        if s["id"].upper() == incident_id.upper():
            return investigate_incident(s)
    raise HTTPException(status_code=404, detail=f"Scenario '{incident_id}' not found.")


@app.get("/eval")
def run_eval() -> dict[str, Any]:
    return evaluate_all_scenarios()
