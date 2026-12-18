"""Background Job Manager and Saved-Run Catalog for the QA-Engine V5 Platform API.

Guarantees:
- Zero mock/simulated progress: every stage log reflects actual Phase 1/2/3 execution.
- Strict credential privacy: operator passwords are held only in local execution scope and
  are never serialized into JobState, stage logs, API responses, or disk artifacts.
- Cooperative cancellation with partial-artifact preservation (already-completed Phase 1 or
  Phase 2 outputs remain saved and inspectable).
- Clear provenance separation between live runs (`live_run`) and saved research fixtures
  (`saved_research_run`).
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from .browser import BrowserSessionV5
from .explorer import WorkflowExplorerV5
from .llm import HybridLLMClient
from .models import ApplicationModelV5, ExplorationBudgets, ExplorationConfig, new_id, utc_now
from .neo4j_store import (
    build_visualization_graph,
    persist_phase2_plan_to_neo4j,
    persist_v5_model_to_neo4j,
)
from .phase2.models import Phase2PlanV5
from .phase2.planner import AdaptivePhase2PlannerV5
from .phase3.confirmation import execute_and_validate_intent
from .phase3.loop import AutonomousClosedLoopV5
from .phase3.models import ClosedLoopReportV5, LoopBudgetsV5, Phase3ConfigV5
from .phase3.runner import Phase3StepRunnerV5

WorkflowMode = Literal[
    "phase1_only",
    "phase1_and_2",
    "full_closed_loop",
    "phase2_from_saved",
    "phase3_from_saved",
    "single_intent",
]

JobStatus = Literal["queued", "running", "cancelling", "completed", "cancelled", "failed"]


class StageLogEntry(BaseModel):
    timestamp: str = Field(default_factory=utc_now)
    stage: str
    message: str


class JobCreateRequest(BaseModel):
    workflow_mode: WorkflowMode = "full_closed_loop"
    target_url: str | None = None
    saved_run_id: str | None = None
    saved_plan_id: str | None = None
    intent_id: str | None = None
    mode: Literal["deterministic", "hybrid"] = "deterministic"
    strategy: Literal["adaptive", "risk_only", "coverage_only", "random"] = "adaptive"
    username: str | None = None
    password: str | None = None
    max_p1_actions: int = Field(default=45, ge=5, le=250)
    max_p1_duration: float = Field(default=75.0, ge=10.0, le=300.0)
    max_p3_iterations: int = Field(default=5, ge=1, le=50)
    max_p3_duration: float = Field(default=90.0, ge=15.0, le=300.0)
    allow_active_security: bool = False
    persist_neo4j: bool = False
    use_historical_memory: bool = False
    headless: bool = True


class JobState(BaseModel):
    job_id: str = Field(default_factory=lambda: new_id("job5"))
    workflow_mode: WorkflowMode
    target_url: str = ""
    mode: Literal["deterministic", "hybrid"] = "deterministic"
    strategy: str = "adaptive"
    status: JobStatus = "queued"
    current_stage: str = "queued"
    credentials_provided: bool = False
    persist_neo4j: bool = False
    use_historical_memory: bool = False
    run_id: str | None = None
    plan_id: str | None = None
    report_id: str | None = None
    partial_artifacts_saved: bool = False
    stage_logs: list[StageLogEntry] = Field(default_factory=list)
    live_metrics: dict[str, Any] = Field(default_factory=dict)
    live_frame_seq: int = 0
    neo4j_status: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    created_at: str = Field(default_factory=utc_now)
    started_at: str | None = None
    finished_at: str | None = None
    elapsed_seconds: float = 0.0


class SavedRunSummary(BaseModel):
    run_id: str
    target_url: str
    architecture: str = "unknown"
    domain: str = "general_web"
    mode: str = "deterministic"
    auth_scope: str = "anonymous"
    origin_kind: Literal["live_run", "saved_research_run"] = "live_run"
    started_at: str = ""
    duration_seconds: float = 0.0
    routes_visited: int = 0
    routes_discovered: int = 0
    templates_count: int = 0
    functionalities_count: int = 0
    entities_count: int = 0
    apis_count: int = 0
    has_phase2: bool = False
    plan_id: str | None = None
    feasible_intents: int = 0
    assertive_intents: int = 0
    has_phase3: bool = False
    report_id: str | None = None
    verdict_counts: dict[str, int] = Field(default_factory=dict)
    source_file: str = ""


def _sanitize_phase1_dict(raw: dict[str, Any]) -> dict[str, Any]:
    """Ensure browser storage snapshots are never exposed to the frontend."""
    for sub in raw.get("substates", []) or []:
        if isinstance(sub, dict) and sub.get("snapshot_storage") is not None:
            sub["snapshot_storage"] = None
    return raw


class SavedRunCatalog:
    """Discovers and loads real saved Phase 1, Phase 2, and Phase 3 JSON artifacts from disk."""

    def __init__(self, repo_root: pathlib.Path) -> None:
        self.repo_root = repo_root
        self.outputs_dir = repo_root / "outputs"
        self.dashboard_dir = self.outputs_dir / "dashboard_runs"
        self.fixtures_dir = repo_root / "tests" / "fixtures"
        self.dashboard_dir.mkdir(parents=True, exist_ok=True)

    def _scan_files(self) -> tuple[dict[str, tuple[pathlib.Path, str]], dict[str, pathlib.Path], dict[str, pathlib.Path]]:
        p1_map: dict[str, tuple[pathlib.Path, str]] = {}
        p2_by_run: dict[str, pathlib.Path] = {}
        p3_by_run: dict[str, pathlib.Path] = {}

        # Scan saved research fixtures first (clearly tagged saved_research_run)
        if self.fixtures_dir.exists():
            for fp in sorted(self.fixtures_dir.glob("*.json")):
                try:
                    data = json.loads(fp.read_text(encoding="utf-8"))
                    rid = data.get("run_id")
                    if rid and "templates" in data and "target_url" in data:
                        p1_map[rid] = (fp, "saved_research_run")
                except Exception:
                    continue

        # Scan live outputs (sorted oldest -> newest so latest artifact per run_id wins)
        if self.outputs_dir.exists():
            json_files = sorted(self.outputs_dir.rglob("*.json"), key=lambda p: p.stat().st_mtime)
            for fp in json_files:
                if fp.stat().st_size > 15_000_000:
                    continue
                try:
                    data = json.loads(fp.read_text(encoding="utf-8"))
                    if not isinstance(data, dict):
                        continue
                    if "run_id" in data and "templates" in data and "target_url" in data:
                        p1_map[data["run_id"]] = (fp, "live_run")
                    elif "plan_id" in data and "baseline_run_id" in data and "ranked_intents" in data:
                        p2_by_run[data["baseline_run_id"]] = fp
                    elif "report_id" in data and "baseline_run_id" in data and "records" in data:
                        p3_by_run[data["baseline_run_id"]] = fp
                except Exception:
                    continue
        return p1_map, p2_by_run, p3_by_run

    def list_runs(self) -> list[SavedRunSummary]:
        p1_map, p2_by_run, p3_by_run = self._scan_files()
        summaries: list[SavedRunSummary] = []
        for run_id, (fp, origin_kind) in p1_map.items():
            try:
                p1 = json.loads(fp.read_text(encoding="utf-8"))
                cov = p1.get("coverage", {})
                p2_fp = p2_by_run.get(run_id)
                p3_fp = p3_by_run.get(run_id)
                plan_id = None
                feasible = 0
                assertive = 0
                if p2_fp and p2_fp.exists():
                    p2 = json.loads(p2_fp.read_text(encoding="utf-8"))
                    plan_id = p2.get("plan_id")
                    intents = p2.get("ranked_intents", [])
                    feasible = len(intents)
                    assertive = sum(1 for i in intents if i.get("verification_mode") == "assertive")
                report_id = None
                verdicts: dict[str, int] = {}
                if p3_fp and p3_fp.exists():
                    p3 = json.loads(p3_fp.read_text(encoding="utf-8"))
                    report_id = p3.get("report_id")
                    verdicts = dict(p3.get("verdict_counts", {}))
                summaries.append(
                    SavedRunSummary(
                        run_id=run_id,
                        target_url=str(p1.get("target_url", "")),
                        architecture=str(p1.get("architecture", "unknown")),
                        domain=str(p1.get("domain", "general_web")),
                        mode=str(p1.get("mode", "deterministic")),
                        auth_scope=str(p1.get("auth_scope", "anonymous")),
                        origin_kind=origin_kind,  # type: ignore[arg-type]
                        started_at=str(p1.get("started_at", "")),
                        duration_seconds=round(float(p1.get("duration_seconds", 0.0)), 2),
                        routes_visited=int(cov.get("routes_visited", 0)),
                        routes_discovered=int(cov.get("routes_discovered", 0)),
                        templates_count=len(p1.get("templates", [])),
                        functionalities_count=len(p1.get("functionalities", [])),
                        entities_count=len(p1.get("entities", [])),
                        apis_count=len(p1.get("api_endpoints", [])),
                        has_phase2=plan_id is not None,
                        plan_id=plan_id,
                        feasible_intents=feasible,
                        assertive_intents=assertive,
                        has_phase3=report_id is not None,
                        report_id=report_id,
                        verdict_counts=verdicts,
                        source_file=str(fp.relative_to(self.repo_root)).replace("\\", "/"),
                    )
                )
            except Exception:
                continue
        # Live runs first, then newest started_at
        summaries.sort(key=lambda s: (1 if s.origin_kind == "live_run" else 0, s.started_at), reverse=True)
        return summaries

    def load_run_bundle(self, run_id: str) -> dict[str, Any] | None:
        p1_map, p2_by_run, p3_by_run = self._scan_files()
        entry = p1_map.get(run_id)
        if entry is None:
            return None
        fp, origin_kind = entry
        p1_raw = _sanitize_phase1_dict(json.loads(fp.read_text(encoding="utf-8")))
        p2_raw = None
        p3_raw = None
        if run_id in p2_by_run:
            p2_raw = json.loads(p2_by_run[run_id].read_text(encoding="utf-8"))
        if run_id in p3_by_run:
            p3_raw = json.loads(p3_by_run[run_id].read_text(encoding="utf-8"))
        return {
            "run_id": run_id,
            "origin_kind": origin_kind,
            "source_file": str(fp.relative_to(self.repo_root)).replace("\\", "/"),
            "phase1": p1_raw,
            "phase2": p2_raw,
            "phase3": p3_raw,
        }

    def load_phase1_model(self, run_id: str) -> ApplicationModelV5 | None:
        p1_map, _, _ = self._scan_files()
        entry = p1_map.get(run_id)
        if entry is None:
            return None
        return ApplicationModelV5.model_validate_json(entry[0].read_text(encoding="utf-8"))

    def load_phase2_plan(self, run_id: str) -> Phase2PlanV5 | None:
        _, p2_by_run, _ = self._scan_files()
        fp = p2_by_run.get(run_id)
        if fp is None or not fp.exists():
            return None
        return Phase2PlanV5.model_validate_json(fp.read_text(encoding="utf-8"))

    def load_phase3_report(self, run_id: str) -> ClosedLoopReportV5 | None:
        _, _, p3_by_run = self._scan_files()
        fp = p3_by_run.get(run_id)
        if fp is None or not fp.exists():
            return None
        return ClosedLoopReportV5.model_validate_json(fp.read_text(encoding="utf-8"))

    def build_graph(self, run_id: str) -> dict[str, Any] | None:
        model = self.load_phase1_model(run_id)
        if model is None:
            return None
        plan = self.load_phase2_plan(run_id)
        report = self.load_phase3_report(run_id)
        return build_visualization_graph(model, plan=plan, loop_report=report)


class JobManagerV5:
    """Async background execution manager for Phase 1, Phase 2, Phase 3, and single-intent jobs."""

    def __init__(self, catalog: SavedRunCatalog) -> None:
        self.catalog = catalog
        self._jobs: dict[str, JobState] = {}
        self._tasks: dict[str, asyncio.Task[Any]] = {}
        self._live_frames: dict[str, bytes] = {}

    def get_live_frame(self, job_id: str) -> bytes | None:
        return self._live_frames.get(job_id)

    def list_jobs(self) -> list[JobState]:
        return sorted(self._jobs.values(), key=lambda j: j.created_at, reverse=True)

    def get_job(self, job_id: str) -> JobState | None:
        return self._jobs.get(job_id)

    def active_job_count(self) -> int:
        return sum(1 for j in self._jobs.values() if j.status in ("queued", "running", "cancelling"))

    def _log(self, job: JobState, stage: str, message: str) -> None:
        job.current_stage = stage
        job.stage_logs.append(StageLogEntry(stage=stage, message=message))
        if len(job.stage_logs) > 80:
            job.stage_logs = job.stage_logs[-80:]

    def _on_progress(self, job: JobState, payload: dict[str, Any]) -> None:
        frame = payload.pop("frame_jpeg", None)
        if isinstance(frame, (bytes, bytearray)) and len(frame) > 0:
            self._live_frames[job.job_id] = bytes(frame)
            job.live_frame_seq += 1
        msg = str(payload.pop("message", "") or "")
        stage = str(payload.pop("stage", job.current_stage) or job.current_stage)
        job.live_metrics = payload
        if msg:
            self._log(job, stage, msg)

    def start_job(self, req: JobCreateRequest) -> JobState:
        # Hold credentials only in local closure (NEVER attach to JobState!)
        creds = {"username": req.username, "password": req.password} if (req.username or req.password) else None
        job = JobState(
            workflow_mode=req.workflow_mode,
            target_url=(req.target_url or "").strip(),
            mode=req.mode,
            strategy=req.strategy,
            status="queued",
            current_stage="queued",
            credentials_provided=creds is not None,
            persist_neo4j=req.persist_neo4j,
            use_historical_memory=req.use_historical_memory,
            run_id=req.saved_run_id,
            plan_id=req.saved_plan_id,
        )
        self._log(job, "queued", f"Job queued ({req.workflow_mode}, mode={req.mode}, strategy={req.strategy})")
        self._jobs[job.job_id] = job
        task = asyncio.create_task(self._run_job(job, req, creds))
        self._tasks[job.job_id] = task
        return job

    def cancel_job(self, job_id: str) -> JobState | None:
        job = self._jobs.get(job_id)
        if job is None:
            return None
        task = self._tasks.get(job_id)
        if task is not None and not task.done():
            job.status = "cancelling"
            self._log(job, "cancelling", "Cancellation requested by operator; stopping active phase safely.")
            task.cancel()
        return job

    async def _run_job(
        self,
        job: JobState,
        req: JobCreateRequest,
        creds: dict[str, str] | None,
    ) -> None:
        t0 = time.perf_counter()
        job.status = "running"
        job.started_at = utc_now()
        out_dir = self.catalog.dashboard_dir

        try:
            model: ApplicationModelV5 | None = None
            plan: Phase2PlanV5 | None = None

            # --- Phase 1: Fresh Exploration OR Load Saved Model ---
            if req.workflow_mode in ("phase1_only", "phase1_and_2", "full_closed_loop"):
                if not req.target_url:
                    raise ValueError("target_url is required for live exploration workflows.")
                self._log(
                    job,
                    "phase1_modeling",
                    f"Starting Phase 1 application modeling on {req.target_url} (max_actions={req.max_p1_actions}, max_duration={req.max_p1_duration}s)",
                )
                p1_cfg = ExplorationConfig(
                    target_url=req.target_url,
                    mode=req.mode,
                    headless=req.headless,
                    auth_credentials=creds,
                    budgets=ExplorationBudgets(
                        max_actions=req.max_p1_actions,
                        max_duration_seconds=req.max_p1_duration,
                    ),
                )
                model = await WorkflowExplorerV5(
                    p1_cfg,
                    progress_callback=lambda payload: self._on_progress(job, payload),
                ).run()
                job.run_id = model.run_id
                p1_path = out_dir / f"{model.run_id}_phase1.json"
                p1_path.write_text(model.model_dump_json(indent=2), encoding="utf-8")
                job.partial_artifacts_saved = True
                self._log(
                    job,
                    "phase1_completed",
                    f"Phase 1 finished ({model.run_id}): {len(model.templates)} templates, "
                    f"{len(model.functionalities)} functionalities, {len(model.entities)} entities, "
                    f"{len(model.api_endpoints)} APIs in {model.duration_seconds:.1f}s.",
                )
                if req.persist_neo4j and req.workflow_mode == "phase1_only":
                    self._log(job, "persisting_neo4j", "Persisting Phase 1 model to Neo4j...")
                    job.neo4j_status["phase1"] = persist_v5_model_to_neo4j(model)
            else:
                if not req.saved_run_id:
                    raise ValueError("saved_run_id is required to continue from a saved application model.")
                model = self.catalog.load_phase1_model(req.saved_run_id)
                if model is None:
                    raise ValueError(f"Saved Phase 1 model not found for run_id='{req.saved_run_id}'.")
                job.run_id = model.run_id
                job.target_url = model.target_url
                self._log(job, "loaded_saved_model", f"Loaded saved Phase 1 model {model.run_id} ({model.target_url}).")

            # --- Phase 2: Test Planning (when requested) ---
            if req.workflow_mode in ("phase1_and_2", "phase2_from_saved"):
                self._log(job, "phase2_planning", f"Building Phase 2 context-aware test plan (mode={req.mode}, strategy={req.strategy})...")
                planner = AdaptivePhase2PlannerV5(model=model, mode=req.mode, strategy=req.strategy)
                plan = await planner.build_initial_plan()
                job.plan_id = plan.plan_id
                p2_path = out_dir / f"{plan.plan_id}_{model.run_id}_phase2.json"
                p2_path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
                job.partial_artifacts_saved = True
                assertive = sum(1 for i in plan.ranked_intents if i.verification_mode == "assertive")
                self._log(
                    job,
                    "phase2_completed",
                    f"Phase 2 finished ({plan.plan_id}): {len(plan.ranked_intents)} feasible intents ({assertive} assertive).",
                )
                if req.persist_neo4j:
                    self._log(job, "persisting_neo4j", "Persisting Phase 1 & Phase 2 knowledge to Neo4j...")
                    job.neo4j_status["phase1"] = persist_v5_model_to_neo4j(model)
                    job.neo4j_status["phase2"] = persist_phase2_plan_to_neo4j(plan)

            # --- Phase 3: Full Closed-Loop Execution & Validation ---
            elif req.workflow_mode in ("full_closed_loop", "phase3_from_saved"):
                self._log(
                    job,
                    "phase2_planning",
                    f"Preparing Phase 2 planner + Phase 3 closed-loop execution (max_iterations={req.max_p3_iterations}, neo4j={req.persist_neo4j})...",
                )
                planner = AdaptivePhase2PlannerV5(model=model, mode=req.mode, strategy=req.strategy)
                plan = await planner.build_initial_plan()
                job.plan_id = plan.plan_id
                p2_path = out_dir / f"{plan.plan_id}_{model.run_id}_phase2.json"
                p2_path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")
                job.partial_artifacts_saved = True
                self._log(
                    job,
                    "phase3_executing",
                    f"Running Phase 3 closed loop over {len(plan.ranked_intents)} planned intents...",
                )
                p3_cfg = Phase3ConfigV5(
                    headless=req.headless,
                    mode=req.mode,
                    auth_credentials=creds,
                    allow_active_security=req.allow_active_security,
                )
                budgets = LoopBudgetsV5(
                    max_iterations=req.max_p3_iterations,
                    max_total_duration_seconds=req.max_p3_duration,
                    persist_neo4j=req.persist_neo4j,
                    use_historical_memory=req.use_historical_memory,
                )
                report = await AutonomousClosedLoopV5(
                    model=model,
                    phase3_config=p3_cfg,
                    budgets=budgets,
                    strategy=req.strategy,
                    planner=planner,
                ).run()
                job.report_id = report.report_id
                job.neo4j_status = report.neo4j_status
                p3_path = out_dir / f"{report.report_id}_{model.run_id}_phase3.json"
                p3_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
                self._log(
                    job,
                    "phase3_completed",
                    f"Phase 3 finished ({report.report_id}): {report.iterations_completed} iterations, verdicts={report.verdict_counts}.",
                )

            # --- Single Selected Test Intent Execution ---
            elif req.workflow_mode == "single_intent":
                if not req.intent_id:
                    raise ValueError("intent_id is required for single_intent execution.")
                plan = self.catalog.load_phase2_plan(model.run_id)
                if plan is None:
                    raise ValueError(f"No saved Phase 2 plan found for run_id='{model.run_id}'.")
                target_intent = next((i for i in plan.ranked_intents if i.intent_id == req.intent_id), None)
                if target_intent is None:
                    raise ValueError(f"Intent '{req.intent_id}' not found in plan '{plan.plan_id}'.")
                job.plan_id = plan.plan_id
                self._log(job, "phase3_executing", f"Executing selected intent '{target_intent.title}'...")
                p3_cfg = Phase3ConfigV5(
                    headless=req.headless,
                    mode=req.mode,
                    auth_credentials=creds,
                    allow_active_security=req.allow_active_security,
                )
                runner = Phase3StepRunnerV5(model, p3_cfg)
                llm_cli = HybridLLMClient(max_requests=2, timeout_s=20.0) if req.mode == "hybrid" else None
                session = BrowserSessionV5(model.target_url, headless=req.headless)
                await session.start()
                try:
                    rec = await execute_and_validate_intent(runner, session, target_intent, plan.plan_id, p3_cfg, llm_client=llm_cli)
                finally:
                    await session.close()
                report = ClosedLoopReportV5(
                    baseline_run_id=model.run_id,
                    plan_id=plan.plan_id,
                    target_url=model.target_url,
                    mode=req.mode,
                    strategy="single_intent",
                    termination_reason="single_intent_completed",
                    iterations_completed=1,
                    verdict_counts={rec.verdict: 1},
                    failure_class_counts=({rec.failure_class: 1} if rec.failure_class != "none" else {}),
                    records=[rec],
                    total_budget=rec.observation.budget,
                )
                job.report_id = report.report_id
                p3_path = out_dir / f"{report.report_id}_{model.run_id}_phase3.json"
                p3_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
                self._log(job, "phase3_completed", f"Single intent finished: verdict={rec.verdict} ({rec.oracle_reason[:100]}).")

            job.status = "completed"
            self._log(job, "completed", "Workflow completed successfully.")
        except asyncio.CancelledError:
            job.status = "cancelled"
            self._log(
                job,
                "cancelled",
                "Job cancelled cleanly. Any completed Phase 1/2 artifacts remain preserved."
                if job.partial_artifacts_saved
                else "Job cancelled cleanly before artifact generation.",
            )
            raise
        except Exception as exc:
            job.status = "failed"
            job.error = str(exc)[:300]
            self._log(job, "failed", f"Execution error: {job.error}")
        finally:
            job.finished_at = utc_now()
            job.elapsed_seconds = round(time.perf_counter() - t0, 2)
