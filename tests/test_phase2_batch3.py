from __future__ import annotations

import pathlib

import pytest

from qa_engine_v5.models import ApplicationModelV5, LLMInvocationRecord
from qa_engine_v5.phase2.context_builder import build_functionality_contexts
from qa_engine_v5.phase2.generator import generate_all_candidates
from qa_engine_v5.phase2.knowledge_base import DualRAGRetrieverV5
from qa_engine_v5.phase2.models import OracleLevel, TestingCategory

V5_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_saved_model(rel_path: str) -> ApplicationModelV5:
    p = V5_ROOT / rel_path
    if not p.exists():
        pytest.skip(f"Saved model not found: {p}")
    return ApplicationModelV5.model_validate_json(p.read_text(encoding="utf-8"))


async def test_batch3_3source_generation_cross_component_oracles_and_hallucination_rejection() -> None:
    model = _load_saved_model("tests/fixtures/03_saucedemo.json")
    _, ctxs = build_functionality_contexts(model)
    rag = DualRAGRetrieverV5()

    # Pick one real functionality + one real authorized non-destructive control for stubbed LLM test
    real_ctx = next(c for c in ctxs if any(ctrl.authorized and ctrl.mutation_risk.value != "destructive" for ctrl in c.local.controls))
    real_ctrl = next(ctrl for ctrl in real_ctx.local.controls if ctrl.authorized and ctrl.mutation_risk.value != "destructive")

    class _StubLLM:
        enabled = True
        def _call_sync(self, purpose, sys_p, digest):
            rec = LLMInvocationRecord(purpose=purpose, provider="stub", model="stub", status="succeeded")
            return (
                {
                    "scenarios": [
                        {
                            "functionality_id": real_ctx.local.functionality_id,
                            "title": "Verify cart state stays consistent across navigation",
                            "testing_category": "data_integrity",
                            "technique": "Cross-Route State Invariant",
                            "control_id": real_ctrl.control_id,
                            "input_value": None,
                            "oracle_level": "cross_component_consistency",
                            "oracle_description": "Cart badge matches items inside /cart.html",
                            "expected_signal": "Item count and title match across views",
                        },
                        {
                            "functionality_id": "fn_hallucinated_999",
                            "title": "Invented feature test",
                            "testing_category": "functional",
                            "technique": "Fake",
                            "control_id": "ctl_fake_999",
                            "oracle_level": "invariant",
                            "oracle_description": "Fake",
                            "expected_signal": "Fake",
                        },
                    ]
                },
                rec,
            )

    app_rows, feasible, rejected, kb_hits, llm_sum = await generate_all_candidates(
        model, ctxs, rag, mode="hybrid", llm=_StubLLM()  # type: ignore[arg-type]
    )

    sources = {i.generation_source for i in feasible}
    assert "deterministic" in sources
    assert "knowledge_driven" in sources
    assert "llm_assisted" in sources

    # LLM accepted 1 grounded scenario and rejected 1 hallucinated scenario
    assert llm_sum["accepted"] == 1
    assert llm_sum["rejected"] == 1

    # Cross-component data consistency oracle generated from RelationalContext
    assert any(
        any(o.oracle_level == OracleLevel.CROSS_COMPONENT_CONSISTENCY for o in i.oracles)
        for i in feasible
    )
    # Every feasible assertive intent has at least one non-technical oracle + technical baseline
    for intent in feasible:
        assert intent.feasible is True
        if intent.verification_mode == "assertive":
            assert any(o.oracle_level != OracleLevel.TECHNICAL_HEALTH for o in intent.oracles)
        assert any(o.check_kind == "no_new_console_errors" for o in intent.oracles)


async def test_batch3_juiceshop_constraint_bva_and_rag_vectors() -> None:
    model = _load_saved_model("tests/fixtures/02_juiceshop.json")
    _, ctxs = build_functionality_contexts(model)
    rag = DualRAGRetrieverV5()

    _, feasible, _, _, _ = await generate_all_candidates(model, ctxs, rag, mode="deterministic")
    assert len(feasible) >= 10
    # Must generate explicit maxlength=160 BVA test from Phase 1 rules + KB-driven tests
    assert any("maxlength" in i.title.lower() or "maxlength" in i.technique.lower() for i in feasible)
    assert any(i.generation_source == "knowledge_driven" and len(i.kb_references) >= 1 for i in feasible)
    assert any(i.testing_category == TestingCategory.AUTHENTICATION for i in feasible)
