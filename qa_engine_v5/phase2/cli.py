from __future__ import annotations

import argparse
import asyncio
import pathlib

from ..models import ApplicationModelV5
from .planner import AdaptivePhase2PlannerV5


def cli() -> None:
    parser = argparse.ArgumentParser(description="QA-Engine V5 Phase 2 Knowledge-Driven Adaptive Test Planner")
    parser.add_argument("model_json", help="Path to frozen Phase 1 ApplicationModelV5 JSON")
    parser.add_argument("--mode", choices=["deterministic", "hybrid"], default="deterministic")
    parser.add_argument("--strategy", choices=["adaptive", "risk_only", "coverage_only", "random"], default="adaptive")
    parser.add_argument("--top", type=int, default=10, help="Number of top ranked intents to display")
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()

    model_path = pathlib.Path(args.model_json)
    model = ApplicationModelV5.model_validate_json(model_path.read_text(encoding="utf-8"))
    planner = AdaptivePhase2PlannerV5(model=model, mode=args.mode, strategy=args.strategy)
    plan = asyncio.run(planner.build_initial_plan())

    out_dir = pathlib.Path(__file__).resolve().parent.parent.parent / "outputs" / "phase2"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = pathlib.Path(args.out) if args.out else (out_dir / f"{plan.plan_id}_{model_path.stem}.json")
    out_file.write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    cm = plan.coverage_matrix
    print(f"Plan ID: {plan.plan_id} | Baseline: {plan.baseline_run_id} | Mode: {plan.mode} | Strategy: {plan.strategy}")
    print(
        f"Coverage Matrix -> Functionalities: {cm.total_functionalities} | Applicable Cells: {cm.total_applicable_cells} | "
        f"Feasible Intents: {len(plan.ranked_intents)} | Rejected: {len(plan.rejected_intents)}"
    )
    if plan.llm_refinement_summary.get("invoked"):
        print(f"LLM Contextual Scenarios -> {plan.llm_refinement_summary}")
    print(f"\nTop {min(args.top, len(plan.ranked_intents))} Ranked Test Intents:")
    for idx, ti in enumerate(plan.ranked_intents[: args.top], start=1):
        top_oracle = ti.oracles[0].oracle_level.value if ti.oracles else "none"
        print(
            f"  {idx:2d}. [{ti.priority.total_score:.3f}] ({ti.generation_source}/{ti.testing_category.value}/{top_oracle}) "
            f"{ti.title} -> {ti.target_route}"
        )
    print(f"\nSaved Phase 2 Plan: {out_file}")


if __name__ == "__main__":
    cli()
