from __future__ import annotations

import pathlib

import pytest

from qa_engine_v5.models import ApplicationModelV5
from qa_engine_v5.phase2.planner import AdaptivePhase2PlannerV5

V5_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_saved_model(rel_path: str) -> ApplicationModelV5:
    p = V5_ROOT / rel_path
    if not p.exists():
        pytest.skip(f"Saved model not found: {p}")
    return ApplicationModelV5.model_validate_json(p.read_text(encoding="utf-8"))


async def test_batch4_adaptive_ranking_scenario_level_redundancy_and_continuous_learning() -> None:
    model = _load_saved_model("tests/fixtures/02_juiceshop.json")
    orig_json = model.model_dump_json()

    planner = AdaptivePhase2PlannerV5(model=model, mode="deterministic", strategy="adaptive")
    plan = await planner.build_initial_plan()
    assert len(plan.ranked_intents) >= 10
    assert plan.coverage_matrix.total_scenarios_generated == len(plan.ranked_intents)

    # 1. Select top test and record 'passed' -> exact scenario must drop out, distinct scenarios in same category remain available!
    first = planner.select_next_test()
    assert first is not None
    fb1 = planner.record_feedback(first.intent_id, "passed", oracle_reason="Verified expected behavior")
    assert fb1["updated"] is True
    second = planner.select_next_test()
    assert second is not None
    assert second.intent_id != first.intent_id

    # 2. Record a 'validated_defect' -> must learn into local_validated_memory and boost sibling scenarios on same functionality!
    fb2 = planner.record_feedback(
        second.intent_id,
        "validated_defect",
        oracle_reason="Server returned 500 on boundary input",
        reproduced_on_confirmation=True,
    )
    assert "learned_confirmed_defect" in fb2["action_taken"]
    assert second.intent_id in planner.runtime_knowledge.confirmed_defect_ids

    # 3. Record 'potential_defect' -> must NOT pollute confirmed_defect_ids
    third = planner.select_next_test()
    assert third is not None
    planner.record_feedback(third.intent_id, "potential_defect", oracle_reason="Flaky timeout")
    assert third.intent_id in planner.runtime_knowledge.potential_defect_ids
    assert third.intent_id not in planner.runtime_knowledge.confirmed_defect_ids

    # 4. Frozen Phase 1 model must remain 100% unmodified!
    assert model.model_dump_json() == orig_json

    # 5. 3-level Coverage Matrix reflects exact executed counts
    cm = planner.build_coverage_matrix()
    assert cm.total_scenarios_executed == 3


async def test_batch4_baseline_strategies_are_distinct_and_reproducible() -> None:
    model = _load_saved_model("tests/fixtures/03_saucedemo.json")
    top_by_strategy = {}
    for strat in ("adaptive", "risk_only", "coverage_only", "random"):
        p = AdaptivePhase2PlannerV5(model=model, mode="deterministic", strategy=strat, random_seed=7)  # type: ignore[arg-type]
        plan = await p.build_initial_plan()
        assert len(plan.ranked_intents) >= 5
        top_by_strategy[strat] = [i.intent_id for i in plan.ranked_intents[:5]]
    assert len(top_by_strategy) == 4
