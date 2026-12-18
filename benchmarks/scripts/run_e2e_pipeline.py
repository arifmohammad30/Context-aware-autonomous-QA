"""Reproducible URL -> Phase 1 -> Phase 2 end-to-end benchmark runner.

Example:
  python benchmarks/scripts/run_e2e_pipeline.py --url https://demo.playwright.dev/todomvc/#/ --mode deterministic
  python benchmarks/scripts/run_e2e_pipeline.py --url http://127.0.0.1:8103 --user standard_user --pass secret_sauce --mode hybrid
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib
import time

from qa_engine_v5.explorer import WorkflowExplorerV5
from qa_engine_v5.models import ExplorationBudgets, ExplorationConfig
from qa_engine_v5.phase2.planner import AdaptivePhase2PlannerV5


async def run_pipeline(args: argparse.Namespace) -> None:
    out_dir = pathlib.Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    creds = {"username": args.username, "password": args.password} if (args.username or args.password) else None

    t0 = time.perf_counter()
    p1_cfg = ExplorationConfig(
        target_url=args.url,
        mode=args.mode,
        headless=not args.headed,
        auth_credentials=creds,
        budgets=ExplorationBudgets(max_actions=args.max_actions, max_duration_seconds=args.max_duration),
    )
    model = await WorkflowExplorerV5(p1_cfg).run()
    t1 = time.perf_counter()

    p1_file = out_dir / f"{model.run_id}_phase1.json"
    p1_file.write_text(model.model_dump_json(indent=2), encoding="utf-8")

    planner = AdaptivePhase2PlannerV5(model=model, mode=args.mode, strategy=args.strategy)
    plan = await planner.build_initial_plan()
    t2 = time.perf_counter()

    p2_file = out_dir / f"{plan.plan_id}_phase2.json"
    p2_file.write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    summary = {
        "target_url": args.url,
        "mode": args.mode,
        "strategy": args.strategy,
        "phase1_seconds": round(t1 - t0, 2),
        "phase2_seconds": round(t2 - t1, 2),
        "total_seconds": round(t2 - t0, 2),
        "routes_visited": model.coverage.routes_visited,
        "routes_discovered": model.coverage.routes_discovered,
        "functionalities": len(model.functionalities),
        "feasible_intents": len(plan.ranked_intents),
        "assertive_intents": sum(1 for i in plan.ranked_intents if i.verification_mode == "assertive"),
        "phase1_file": str(p1_file),
        "phase2_file": str(p2_file),
    }
    print(json.dumps(summary, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description="Reproducible Phase 1 -> Phase 2 Pipeline Benchmark")
    parser.add_argument("--url", required=True)
    parser.add_argument("--mode", choices=["deterministic", "hybrid"], default="deterministic")
    parser.add_argument("--strategy", choices=["adaptive", "risk_only", "coverage_only", "random"], default="adaptive")
    parser.add_argument("--max-actions", type=int, default=45)
    parser.add_argument("--max-duration", type=float, default=75.0)
    parser.add_argument("--user", dest="username", type=str, default=None)
    parser.add_argument("--pass", dest="password", type=str, default=None)
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--out-dir", default="outputs/e2e_benchmark")
    asyncio.run(run_pipeline(parser.parse_args()))


if __name__ == "__main__":
    main()
