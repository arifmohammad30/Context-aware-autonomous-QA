"""CLI entrypoint for QA-Engine V5 Closed-Loop Autonomous Testing (Phase 1 -> Phase 2 -> Phase 3)."""

from __future__ import annotations

import argparse
import asyncio
import pathlib

from ..explorer import WorkflowExplorerV5
from ..models import ApplicationModelV5, ExplorationBudgets, ExplorationConfig
from .loop import AutonomousClosedLoopV5
from .models import LoopBudgetsV5, Phase3ConfigV5


def cli() -> None:
    parser = argparse.ArgumentParser(description="QA-Engine V5 Closed-Loop Autonomous Web Testing")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", type=str, help="Run full fresh URL -> Phase 1 -> Phase 2 -> Phase 3 pipeline")
    src.add_argument("--model-json", type=str, help="Run Phase 2 + Phase 3 closed loop from a saved Phase 1 JSON")

    parser.add_argument("--mode", choices=["deterministic", "hybrid"], default="deterministic")
    parser.add_argument("--strategy", choices=["adaptive", "risk_only", "coverage_only", "random"], default="adaptive")
    parser.add_argument("--max-iterations", type=int, default=6)
    parser.add_argument("--max-duration", type=float, default=120.0)
    parser.add_argument("--max-p1-actions", type=int, default=45)
    parser.add_argument("--max-p1-duration", type=float, default=75.0)
    parser.add_argument("--user", dest="username", type=str, default=None)
    parser.add_argument("--pass", dest="password", type=str, default=None)
    parser.add_argument("--allow-active-security", action="store_true")
    parser.add_argument("--neo4j", action="store_true", help="Persist cross-phase graph to Neo4j when available")
    parser.add_argument("--use-historical-memory", action="store_true", help="Hydrate cross-run validated defects from Neo4j")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()

    creds = {"username": args.username, "password": args.password} if (args.username or args.password) else None
    out_dir = pathlib.Path(__file__).resolve().parent.parent.parent / "outputs" / "phase3"
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.url:
        p1_cfg = ExplorationConfig(
            target_url=args.url,
            mode=args.mode,
            headless=not args.headed,
            auth_credentials=creds,
            budgets=ExplorationBudgets(max_actions=args.max_p1_actions, max_duration_seconds=args.max_p1_duration),
        )
        model = asyncio.run(WorkflowExplorerV5(p1_cfg).run())
        p1_file = out_dir / f"{model.run_id}_phase1.json"
        p1_file.write_text(model.model_dump_json(indent=2), encoding="utf-8")
        print(f"Phase 1 completed: {model.run_id} ({len(model.templates)} templates, {len(model.functionalities)} funcs) -> {p1_file}")
    else:
        model = ApplicationModelV5.model_validate_json(pathlib.Path(args.model_json).read_text(encoding="utf-8"))

    p3_cfg = Phase3ConfigV5(
        headless=not args.headed,
        mode=args.mode,
        auth_credentials=creds,
        allow_active_security=args.allow_active_security,
    )
    budgets = LoopBudgetsV5(
        max_iterations=args.max_iterations,
        max_total_duration_seconds=args.max_duration,
        use_historical_memory=args.use_historical_memory,
        persist_neo4j=args.neo4j,
    )
    report = asyncio.run(
        AutonomousClosedLoopV5(model=model, phase3_config=p3_cfg, budgets=budgets, strategy=args.strategy).run()
    )

    out_file = pathlib.Path(args.out) if args.out else (out_dir / f"{report.report_id}_{model.run_id}.json")
    out_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    print(
        f"Closed-Loop Report: {report.report_id} | Mode: {report.mode} | Strategy: {report.strategy} | "
        f"Termination: {report.termination_reason} | Iterations: {report.iterations_completed}"
    )
    print(f"Verdicts: {report.verdict_counts} | Failure Classes: {report.failure_class_counts}")
    print(f"Coverage: {report.final_coverage_summary} | Runtime Discoveries: {len(report.runtime_discoveries)}")
    print(
        f"Budget: actions={report.total_budget.browser_actions_executed}, navs={report.total_budget.navigations_executed}, "
        f"confirmations={report.total_budget.confirmation_replays}, llm_calls={report.total_budget.llm_calls}, "
        f"total_ms={report.total_budget.total_ms:.1f}ms"
    )
    if args.neo4j:
        print(f"Neo4j Status: {report.neo4j_status}")
    print(f"Saved Closed-Loop Report: {out_file}")


if __name__ == "__main__":
    cli()
