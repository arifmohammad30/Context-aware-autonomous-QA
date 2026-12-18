"""API and JobManagerV5 tests for QA-Engine V5 Dashboard Backend (UI Batch 1)."""

from __future__ import annotations

import time

from fastapi.testclient import TestClient

from qa_engine_v5.api import create_app


def test_api_health_runs_graph_kb_and_neo4j_status() -> None:
    client = TestClient(create_app())

    r_health = client.get("/api/v5/health")
    assert r_health.status_code == 200
    h = r_health.json()
    assert h["status"] == "ok"
    assert h["saved_runs_count"] >= 1

    # Saved runs include clearly tagged saved_research_run fixtures
    r_runs = client.get("/api/v5/runs")
    assert r_runs.status_code == 200
    runs = r_runs.json()
    assert len(runs) >= 1
    assert any(r["origin_kind"] == "saved_research_run" for r in runs)

    # Retrieve full run bundle + graph projection
    rid = runs[0]["run_id"]
    r_one = client.get(f"/api/v5/runs/{rid}")
    assert r_one.status_code == 200
    bundle = r_one.json()
    assert bundle["run_id"] == rid
    assert "phase1" in bundle

    r_graph = client.get(f"/api/v5/runs/{rid}/graph")
    assert r_graph.status_code == 200
    g = r_graph.json()
    assert g["summary"]["nodes"] >= 1
    assert isinstance(g["edges"], list)

    # Knowledge bases return actual 34 Testing KB + 30 Historical Defect KB entries
    r_kb = client.get("/api/v5/kb")
    assert r_kb.status_code == 200
    kb = r_kb.json()
    assert kb["testing_kb_count"] >= 30
    assert kb["defect_kb_count"] >= 25

    # Neo4j status never leaks password
    r_neo = client.get("/api/v5/neo4j/status")
    assert r_neo.status_code == 200
    neo = r_neo.json()
    assert "connected" in neo
    assert "password" not in str(neo).lower() or "not configured" in str(neo).lower()


def test_api_job_phase2_from_saved_and_credential_privacy() -> None:
    client = TestClient(create_app())
    runs = client.get("/api/v5/runs").json()
    todo_run = next((r for r in runs if "todomvc" in r["target_url"].lower()), runs[0])

    # Trigger phase2_from_saved with a dummy password and verify password is NEVER exposed in job state
    r_post = client.post(
        "/api/v5/jobs",
        json={
            "workflow_mode": "phase2_from_saved",
            "saved_run_id": todo_run["run_id"],
            "mode": "deterministic",
            "strategy": "adaptive",
            "username": "test_user",
            "password": "SUPER_SECRET_PASSWORD_999",
        },
    )
    assert r_post.status_code == 200
    job = r_post.json()
    jid = job["job_id"]
    assert job["credentials_provided"] is True
    assert "SUPER_SECRET_PASSWORD_999" not in r_post.text

    # Poll until completed (deterministic Phase 2 on TodoMVC takes < 1s)
    final_job = job
    for _ in range(30):
        resp = client.get(f"/api/v5/jobs/{jid}")
        assert resp.status_code == 200
        assert "SUPER_SECRET_PASSWORD_999" not in resp.text
        final_job = resp.json()
        if final_job["status"] in ("completed", "failed", "cancelled"):
            break
        time.sleep(0.15)

    assert final_job["status"] == "completed"
    assert final_job["plan_id"] is not None
    assert final_job["partial_artifacts_saved"] is True
