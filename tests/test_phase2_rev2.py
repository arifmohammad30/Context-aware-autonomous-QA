from __future__ import annotations

import pathlib

import pytest

from qa_engine_v5.models import ApplicationModelV5
from qa_engine_v5.phase2.models import TestingCategory
from qa_engine_v5.phase2.planner import AdaptivePhase2PlannerV5

V5_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_saved(rel_path: str) -> ApplicationModelV5:
    p = V5_ROOT / rel_path
    if not p.exists():
        pytest.skip(f"Missing saved model: {p}")
    return ApplicationModelV5.model_validate_json(p.read_text(encoding="utf-8"))


async def test_rev2_todomvc_generates_meaningful_behavioral_scenarios() -> None:
    model = _load_saved("tests/fixtures/07_todomvc_fixed.json")
    planner = AdaptivePhase2PlannerV5(model=model, mode="deterministic", strategy="adaptive")
    plan = await planner.build_initial_plan()
    # Must generate genuine standalone input / state-filter behavioral scenarios, not just 3 responsive checks!
    cats = {i.testing_category for i in plan.ranked_intents}
    assert TestingCategory.STATE in cats or TestingCategory.FUNCTIONAL in cats
    assert any("What needs to be done?" in i.title for i in plan.ranked_intents)
    assert all(ctx.local.behavior_profile is not None for ctx in planner.contexts)


async def test_rev2_books_to_scrape_no_bogus_cart_consistency() -> None:
    model = _load_saved("tests/fixtures/09_books_final.json")
    planner = AdaptivePhase2PlannerV5(model=model, mode="deterministic", strategy="adaptive")
    plan = await planner.build_initial_plan()
    # Zero bogus cart-to-cart consistency tests on static Books to Scrape!
    assert not any(
        any(o.check_kind == "cross_route_item_price_consistency" for o in i.oracles)
        for i in plan.ranked_intents
    )
    # Route-level NFR budgeting: responsive checks <= number of unique visited routes
    resp_intents = [i for i in plan.ranked_intents if i.testing_category == TestingCategory.RESPONSIVE]
    unique_routes = {rp for f in model.functionalities for rp in f.route_patterns}
    assert len(resp_intents) <= len(unique_routes)


async def test_rev2_joint_dual_rag_confirmation_spawning_4metric_coverage_and_runtime_evidence() -> None:
    model = _load_saved("tests/fixtures/02_juiceshop_final.json")
    orig_json = model.model_dump_json()
    planner = AdaptivePhase2PlannerV5(model=model, mode="deterministic", strategy="adaptive")
    plan = await planner.build_initial_plan()

    # Joint Dual-RAG fusion: at least one scenario combines Testing KB + Historical Defect KB
    assert any(len(i.kb_references) >= 2 for i in plan.ranked_intents)
    # Active BOLA/BFLA without authorization must NOT be feasible in default safe mode
    assert not any("bola" in i.title.lower() or "bfla" in i.title.lower() for i in plan.ranked_intents)

    # 1. Blocked / execution_failed must NOT increment verified_behavioral_covered
    first = planner.select_next_test()
    assert first is not None
    planner.record_feedback(first.intent_id, "blocked", oracle_reason="[SIMULATED] Missing role")
    cm1 = planner.build_coverage_matrix()
    assert cm1.total_attempts == 1
    assert cm1.total_verified_behavioral_covered == 0

    # 2. potential_defect MUST automatically spawn a high-priority Confirmation 2/2 intent!
    second = planner.select_next_test()
    assert second is not None
    fb_pot = planner.record_feedback(second.intent_id, "potential_defect", oracle_reason="[SIMULATED] Transient 500")
    assert fb_pot["spawned_confirmation_id"] is not None
    assert any(i.intent_id == fb_pot["spawned_confirmation_id"] for i in planner.intents)

    # 3. ingest_runtime_evidence MUST generate a brand-new scenario without mutating frozen Phase 1!
    before_count = len(planner.intents)
    rt = planner.ingest_runtime_evidence(
        functionality_id=planner.contexts[0].local.functionality_id,
        evidence_note="[SIMULATED] Discovered coupon discount calculation on checkout",
        newly_observed_capabilities=["has_numeric_input", "has_constraints"],
        target_category=TestingCategory.BUSINESS_LOGIC,
    )
    assert rt["updated"] is True
    assert len(rt["new_intents"]) == 1
    assert len(planner.intents) == before_count + 1
    assert model.model_dump_json() == orig_json


async def test_rev3_demoblaze_anonymous_route_not_falsely_auth_blocked() -> None:
    model = _load_saved("tests/fixtures/11_demoblaze.json")
    planner = AdaptivePhase2PlannerV5(model=model, mode="deterministic", strategy="adaptive")
    plan = await planner.build_initial_plan()
    assert len(plan.ranked_intents) >= 5
    assert all(i.pre_execution_readiness != "blocked_by_policy" for i in plan.ranked_intents)

