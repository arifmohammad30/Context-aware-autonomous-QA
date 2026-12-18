from __future__ import annotations

import pathlib

import pytest

from qa_engine_v5.models import ApplicationModelV5
from qa_engine_v5.phase2.context_builder import build_functionality_contexts
from qa_engine_v5.phase2.knowledge_base import DualRAGRetrieverV5
from qa_engine_v5.phase2.models import TestingCategory

V5_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_saved_model(rel_path: str) -> ApplicationModelV5:
    p = V5_ROOT / rel_path
    if not p.exists():
        pytest.skip(f"Saved model not found: {p}")
    return ApplicationModelV5.model_validate_json(p.read_text(encoding="utf-8"))


def test_batch2_kb_loaded_with_3_defect_layers_and_22_category_mapping() -> None:
    rag = DualRAGRetrieverV5()
    assert len(rag.testing_entries) == 34
    assert len(rag.defect_entries) == 30
    assert all(len(e.testing_categories) >= 1 for e in rag.all_entries)
    assert all(e.defect_layer == "methodology" for e in rag.testing_entries)
    assert any(e.defect_layer == "historical_bug" for e in rag.defect_entries)


def test_batch2_4stage_hybrid_retrieval_on_juiceshop_and_environmental_gate() -> None:
    model = _load_saved_model("tests/fixtures/02_juiceshop.json")
    _, ctxs = build_functionality_contexts(model)
    rag = DualRAGRetrieverV5()

    auth_ctxs = [c for c in ctxs if c.local.capabilities.get("has_auth_signals")]
    assert len(auth_ctxs) >= 1
    t_hits, d_hits = rag.retrieve(auth_ctxs[0], TestingCategory.AUTHENTICATION)
    assert len(t_hits) >= 1
    assert len(d_hits) >= 1
    assert all(TestingCategory.AUTHENTICATION in h.entry.testing_categories for h in t_hits)
    assert all(h.capability_match_ratio > 0.0 for h in t_hits)

    # Environmental HTTP clipboard artifact MUST be rejected from local_validated_memory
    ok_env, reason_env = rag.learn_validated_defect(
        {
            "intent_id": "ti_clip",
            "verdict": "potential_defect",
            "application_url": "http://www.uitestingplayground.com/shadowdom",
            "oracle_reason": "Cannot read properties of undefined (reading 'writeText')",
            "reproduced_on_confirmation": False,
        }
    )
    assert ok_env is False
    assert "insecure_context" in reason_env or "unconfirmed" in reason_env

    # Confirmed genuine defect MUST enter local_validated_memory and boost retrieval
    ok_real, eid = rag.learn_validated_defect(
        {
            "intent_id": "ti_real_auth",
            "verdict": "validated_defect",
            "testing_category": "authentication",
            "functionality_name": auth_ctxs[0].local.functionality_name,
            "title": "Login accepts SQL-like bypass payload",
            "oracle_reason": "POST /rest/user/login returned 200 for malformed credential",
            "reproduced_on_confirmation": True,
        }
    )
    assert ok_real is True
    _, d_hits_after = rag.retrieve(auth_ctxs[0], TestingCategory.AUTHENTICATION)
    assert any(h.entry.defect_layer == "local_validated_memory" for h in d_hits_after)
