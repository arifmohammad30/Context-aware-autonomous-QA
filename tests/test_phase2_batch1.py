from __future__ import annotations

import pathlib

import pytest

from qa_engine_v5.models import ApplicationModelV5
from qa_engine_v5.phase2.applicability import evaluate_applicability_for_context
from qa_engine_v5.phase2.context_builder import build_functionality_contexts
from qa_engine_v5.phase2.models import ALL_22_CATEGORIES, TestingCategory

V5_ROOT = pathlib.Path(__file__).resolve().parent.parent


def _load_saved_model(rel_path: str) -> ApplicationModelV5:
    p = V5_ROOT / rel_path
    if not p.exists():
        pytest.skip(f"Saved model not found: {p}")
    return ApplicationModelV5.model_validate_json(p.read_text(encoding="utf-8"))


def test_batch1_saucedemo_3level_context_and_22_categories() -> None:
    model = _load_saved_model("tests/fixtures/03_saucedemo.json")
    global_ctx, ctxs = build_functionality_contexts(model)

    assert global_ctx.has_authentication is True
    assert global_ctx.has_commerce_flow is True
    assert len(ctxs) == len(model.functionalities)

    # Relational context: Cart/Product functionalities should see connected neighbors via Product/Cart/CheckoutOrder
    cart_ctxs = [c for c in ctxs if c.local.functionality_category == "cart_checkout"]
    assert len(cart_ctxs) >= 1
    assert any(len(c.relational.connected_functionalities) >= 1 for c in cart_ctxs)
    assert any(len(c.relational.entity_relationships) >= 1 for c in cart_ctxs)

    # 22-category evaluation on a cart functionality
    app_rows = evaluate_applicability_for_context(cart_ctxs[0])
    assert len(app_rows) == 22
    by_cat = {r.category: r for r in app_rows}
    assert set(by_cat.keys()) == set(ALL_22_CATEGORIES)
    assert TestingCategory.LOCALIZATION in by_cat
    assert by_cat[TestingCategory.DATA_INTEGRITY].applicability in ("applicable", "conditional")
    # Authorization must distinguish applicability from single-account execution readiness
    assert by_cat[TestingCategory.AUTHORIZATION].applicability == "conditional"
    assert by_cat[TestingCategory.AUTHORIZATION].execution_readiness == "blocked"
    # Compatibility must be applicable yet unsupported in single-Chromium prototype
    assert by_cat[TestingCategory.COMPATIBILITY].applicability == "applicable"
    assert by_cat[TestingCategory.COMPATIBILITY].automation_support == "unsupported"


def test_batch1_juiceshop_localization_and_api_applicability() -> None:
    model = _load_saved_model("tests/fixtures/02_juiceshop.json")
    global_ctx, ctxs = build_functionality_contexts(model)
    assert global_ctx.has_backend_apis is True
    assert global_ctx.has_locale_controls is True  # Juice Shop has Language entity / selector

    # At least one functionality should have Localization applicable & Asynchronous applicable
    all_rows = [r for ctx in ctxs for r in evaluate_applicability_for_context(ctx)]
    assert any(r.category == TestingCategory.LOCALIZATION and r.applicability == "applicable" for r in all_rows)
    assert any(r.category == TestingCategory.ASYNCHRONOUS and r.applicability == "applicable" for r in all_rows)


def test_batch1_todomvc_honest_unknown_localization_and_no_false_auth() -> None:
    model = _load_saved_model("tests/fixtures/07_todomvc_fixed.json")
    global_ctx, ctxs = build_functionality_contexts(model)
    assert global_ctx.has_authentication is False
    assert len(ctxs) >= 1
    by_cat = {r.category: r for r in evaluate_applicability_for_context(ctxs[0])}
    assert by_cat[TestingCategory.AUTHENTICATION].applicability == "not_applicable"
    assert by_cat[TestingCategory.LOCALIZATION].applicability == "unknown"
