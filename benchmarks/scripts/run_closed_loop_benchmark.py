"""Reproducible Closed-Loop (Phase 1 -> Phase 2 -> Phase 3 + Optional Neo4j) Benchmark Script.

Example:
  python benchmarks/scripts/run_closed_loop_benchmark.py --model-json tests/fixtures/07_todomvc_fixed.json --mode deterministic --max-iterations 3
  python benchmarks/scripts/run_closed_loop_benchmark.py --url https://quotes.toscrape.com/ --mode deterministic --max-iterations 4 --neo4j
"""

from __future__ import annotations

import argparse
import asyncio
import json
import pathlib

from qa_engine_v5.explorer import WorkflowExplorerV5
from qa_engine_v5.models import ApplicationModelV5, ExplorationBudgets, ExplorationConfig
from qa_engine_v5.neo4j_store import build_visualization_graph
from qa_engine_v5.phase3 import AutonomousClosedLoopV5, LoopBudgetsV5, Phase3ConfigV5


async def run_benchmark(args: argparse.Namespace) -> None:
    out_dir = pathlib.Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    creds = {"username": args.username, "password": args.password} if (args.username or args.password) else None

    if args.url:
        p1_cfg = ExplorationConfig(
            target_url=args.url,
            mode=args.mode,
            headless=not args.headed,
            auth_credentials=creds,
            budgets=ExplorationBudgets(max_actions=args.max_p1_actions, max_duration_seconds=args.max_p1_duration),
        )
        model = await WorkflowExplorerV5(p1_cfg).run()
        (out_dir / f"{model.run_id}_phase1.json").write_text(model.model_dump_json(indent=2), encoding="utf-8")
    else:
        model = ApplicationModelV5.model_validate_json(pathlib.Path(args.model_json).read_text(encoding="utf-8"))

    report = await AutonomousClosedLoopV5(
        model=model,
        phase3_config=Phase3ConfigV5(headless=not args.headed, mode=args.mode, auth_credentials=creds),
        budgets=LoopBudgetsV5(
            max_iterations=args.max_iterations,
            max_total_duration_seconds=args.max_duration,
            persist_neo4j=args.neo4j,
            use_historical_memory=args.use_historical_memory,
        ),
        strategy=args.strategy,
    ).run()

    rep_file = out_dir / f"{report.report_id}_closed_loop.json"
    rep_file.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    viz = build_visualization_graph(model, loop_report=report)
    viz_file = out_dir / f"{report.report_id}_graph.json"
    viz_file.write_text(json.dumps(viz, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "report_id": report.report_id,
                "baseline_run_id": report.baseline_run_id,
                "mode": report.mode,
                "strategy": report.strategy,
                "termination_reason": report.termination_reason,
                "iterations_completed": report.iterations_completed,
                "verdict_counts": report.verdict_counts,
                "final_coverage_summary": report.final_coverage_summary,
                "budget": report.total_budget.model_dump(),
                "neo4j_status": report.neo4j_status,
                "report_file": str(rep_file),
                "graph_file": str(viz_file),
            },
            indent=2,
        )
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Reproducible Closed-Loop Benchmark Runner")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", type=str)
    src.add_argument("--model-json", type=str)
    parser.add_argument("--mode", choices=["deterministic", "hybrid"], default="deterministic")
    parser.add_argument("--strategy", choices=["adaptive", "risk_only", "coverage_only", "random"], default="adaptive")
    parser.add_argument("--max-iterations", type=int, default=4)
    parser.add_argument("--max-duration", type=float, default=90.0)
    parser.add_argument("--max-p1-actions", type=int, default=35)
    parser.add_argument("--max-p1-duration", type=float, default=65.0)
    parser.add_argument("--user", dest="username", type=str, default=None)
    parser.add_argument("--pass", dest="password", type=str, default=None)
    parser.add_argument("--neo4j", action="store_true")
    parser.add_argument("--use-historical-memory", action="store_true")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--out-dir", default="outputs/closed_loop_benchmark")
    asyncio.run(run_benchmark(parser.parse_args()))


if __name__ == "__main__":
    main()
