"""FastAPI Platform API for QA-Engine V5 (Autonomous Web Testing Dashboard Backend)."""

from __future__ import annotations

import pathlib
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .explorer import WorkflowExplorerV5
from .job_manager import JobCreateRequest, JobManagerV5, JobState, SavedRunCatalog, SavedRunSummary
from .models import ApplicationModelV5, ExplorationBudgets, ExplorationConfig
from .neo4j_store import SCHEMA_VERSION, load_neo4j_settings, persist_v5_model_to_neo4j
from .phase2.knowledge_base import DualRAGRetrieverV5

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "outputs"
OUT_DIR.mkdir(parents=True, exist_ok=True)


class ExploreRequest(BaseModel):
    target_url: str
    mode: Literal["deterministic", "hybrid"] = "hybrid"
    max_actions: int = 60
    max_duration_seconds: float = 90.0
    max_repeat_samples: int = 2
    persist_neo4j: bool = False


def _query_neo4j_health() -> dict[str, Any]:
    """Read-only Neo4j connectivity & label count check without exposing credentials."""
    cfg = load_neo4j_settings()
    if not cfg.get("password"):
        return {
            "connected": False,
            "schema_version": SCHEMA_VERSION,
            "database": cfg.get("database", "neo4j"),
            "reason": "NEO4J_PASSWORD not configured",
            "node_counts": {},
        }
    try:
        from neo4j import GraphDatabase  # type: ignore
    except ImportError:
        return {
            "connected": False,
            "schema_version": SCHEMA_VERSION,
            "database": cfg.get("database", "neo4j"),
            "reason": "neo4j python driver not installed",
            "node_counts": {},
        }
    drv = None
    try:
        drv = GraphDatabase.driver(cfg["uri"], auth=(cfg["user"], cfg["password"]), connection_timeout=3)
        drv.verify_connectivity()
        with drv.session(database=cfg["database"]) as sess:
            rows = list(sess.run("MATCH (n) RETURN labels(n)[0] AS lbl, count(n) AS cnt ORDER BY cnt DESC"))
            counts = {str(r["lbl"]): int(r["cnt"]) for r in rows if r["lbl"]}
        return {
            "connected": True,
            "schema_version": SCHEMA_VERSION,
            "database": cfg["database"],
            "node_counts": counts,
        }
    except Exception as exc:
        return {
            "connected": False,
            "schema_version": SCHEMA_VERSION,
            "database": cfg.get("database", "neo4j"),
            "reason": f"{type(exc).__name__}: {str(exc)[:120]}",
            "node_counts": {},
        }
    finally:
        if drv is not None:
            drv.close()


def _query_all_neo4j_defects(limit: int = 50) -> dict[str, Any]:
    cfg = load_neo4j_settings()
    if not cfg.get("password"):
        return {"connected": False, "defects": []}
    try:
        from neo4j import GraphDatabase  # type: ignore
    except ImportError:
        return {"connected": False, "defects": []}
    drv = None
    try:
        drv = GraphDatabase.driver(cfg["uri"], auth=(cfg["user"], cfg["password"]), connection_timeout=3)
        drv.verify_connectivity()
        with drv.session(database=cfg["database"]) as sess:
            rows = sess.run(
                """
                MATCH (app:ApplicationV5)-[:HAS_VALIDATED_DEFECT]->(vd:ValidatedDefectV5)
                RETURN app.origin AS origin, vd ORDER BY vd.updated_at DESC LIMIT $lim
                """,
                lim=limit,
            )
            defects = []
            for r in rows:
                d = dict(r["vd"])
                d["origin"] = r["origin"]
                defects.append(d)
        return {"connected": True, "defects": defects}
    except Exception as exc:
        return {"connected": False, "reason": str(exc)[:120], "defects": []}
    finally:
        if drv is not None:
            drv.close()


def create_app(repo_root: pathlib.Path | None = None) -> FastAPI:
    root = repo_root or REPO_ROOT
    catalog = SavedRunCatalog(root)
    job_manager = JobManagerV5(catalog)

    app = FastAPI(title="QA-Engine Platform API", version="5.3.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:4173",
            "http://127.0.0.1:4173",
        ],
        allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    @app.get("/api/v5/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": "5.3.0",
            "schema_version": SCHEMA_VERSION,
            "active_jobs": job_manager.active_job_count(),
            "saved_runs_count": len(catalog.list_runs()),
        }

    # --- Background Job Lifecycle ---
    @app.post("/api/v5/jobs", response_model=JobState)
    async def create_job(req: JobCreateRequest) -> JobState:
        return job_manager.start_job(req)

    @app.get("/api/v5/jobs", response_model=list[JobState])
    def list_jobs() -> list[JobState]:
        return job_manager.list_jobs()

    @app.get("/api/v5/jobs/{job_id}", response_model=JobState)
    def get_job(job_id: str) -> JobState:
        job = job_manager.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
        return job

    @app.post("/api/v5/jobs/{job_id}/cancel", response_model=JobState)
    def cancel_job(job_id: str) -> JobState:
        job = job_manager.cancel_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
        return job

    # --- Saved & Live Run Retrieval ---
    @app.get("/api/v5/runs", response_model=list[SavedRunSummary])
    def list_runs() -> list[SavedRunSummary]:
        return catalog.list_runs()

    @app.get("/api/v5/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        bundle = catalog.load_run_bundle(run_id)
        if bundle is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
        return bundle

    @app.get("/api/v5/jobs/{job_id}/screenshot")
    def get_job_screenshot(job_id: str) -> Response:
        frame = job_manager.get_live_frame(job_id)
        if not frame:
            raise HTTPException(status_code=404, detail="No live viewport frame available yet")
        return Response(
            content=frame,
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store, max-age=0"},
        )

    @app.get("/api/v5/runs/{run_id}/graph")
    def get_run_graph(run_id: str) -> dict[str, Any]:
        graph = catalog.build_graph(run_id)
        if graph is None:
            raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
        return graph

    # --- Knowledge Bases & Neo4j ---
    @app.get("/api/v5/kb")
    def get_knowledge_bases() -> dict[str, Any]:
        rag = DualRAGRetrieverV5()
        return {
            "testing_kb_count": len(rag.testing_entries),
            "defect_kb_count": len(rag.defect_entries),
            "testing_kb": [e.model_dump(mode="json") for e in rag.testing_entries],
            "defect_kb": [e.model_dump(mode="json") for e in rag.defect_entries],
        }

    @app.get("/api/v5/neo4j/status")
    def neo4j_status() -> dict[str, Any]:
        return _query_neo4j_health()

    @app.get("/api/v5/neo4j/defects")
    def neo4j_defects(limit: int = 50) -> dict[str, Any]:
        return _query_all_neo4j_defects(limit=max(1, min(limit, 200)))

    # --- Backward-compatible direct Phase 1 endpoint ---
    @app.post("/api/v5/phase1/explore", response_model=ApplicationModelV5)
    async def explore(req: ExploreRequest) -> ApplicationModelV5:
        cfg = ExplorationConfig(
            target_url=req.target_url,
            mode=req.mode,
            budgets=ExplorationBudgets(
                max_actions=req.max_actions,
                max_duration_seconds=req.max_duration_seconds,
                max_repeat_samples=req.max_repeat_samples,
            ),
        )
        model = await WorkflowExplorerV5(cfg).run()
        out_path = OUT_DIR / f"{model.run_id}.json"
        out_path.write_text(model.model_dump_json(indent=2), encoding="utf-8")
        if req.persist_neo4j:
            persist_v5_model_to_neo4j(model)
        return model

    return app


app = create_app()
