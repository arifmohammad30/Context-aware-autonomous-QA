from __future__ import annotations

import asyncio
import re
from typing import Any

from ..llm import HybridLLMClient
from ..models import ActionType, ApplicationModelV5, ControlNode, FormContainer, MutationRisk
from .applicability import evaluate_applicability_for_context
from .knowledge_base import DualRAGRetrieverV5
from .models import (
    CategoryApplicability,
    FunctionalityTestContext,
    OracleLevel,
    OracleSpecV5,
    RetrievedKBHitV5,
    TestIntentV5,
    TestStepV5,
    TestingCategory,
)
from .oracle_planner import validate_feasibility_and_oracles

_SUBMIT_HINT_RE = re.compile(r"\b(submit|log\s*in|sign\s*in|register|sign\s*up|save|continue|send|apply|search|add)\b", re.I)
_CHROME_OR_COOKIE_BTN_RE = re.compile(r"\b(cookie|dismiss|close|skip to content|language|back to homepage|open sidenav|toggle navigation)\b", re.I)
_CART_VIEW_RE = re.compile(r"/(cart|view_cart|basket|checkout)", re.I)
_DETAIL_VIEW_RE = re.compile(r"/(product_details|inventory-item|prod\.html|catalogue/\{slug\}_\{id\}|reservation/)", re.I)
_FILTER_TAB_RE = re.compile(r"\b(all|active|completed|pending|open|closed|next|previous)\b", re.I)


def _pick_form_submit(form: FormContainer, controls_by_id: dict[str, ControlNode]) -> ControlNode | None:
    cands = [
        controls_by_id[sid]
        for sid in form.submit_control_ids
        if sid in controls_by_id
        and controls_by_id[sid].authorized
        and controls_by_id[sid].mutation_risk != MutationRisk.DESTRUCTIVE
        and controls_by_id[sid].tag != "a"
    ]
    if not cands:
        return None
    cands.sort(
        key=lambda c: (
            1 if c.action_type == ActionType.SUBMIT else 0,
            1 if _SUBMIT_HINT_RE.search(c.label) else 0,
        ),
        reverse=True,
    )
    return cands[0]


def _make_step(idx: int, action: str, route: str, ctrl: ControlNode | None = None, val: str | None = None, note: str = "") -> TestStepV5:
    return TestStepV5(
        step_index=idx,
        action=action,  # type: ignore[arg-type]
        target_route=route,
        control_id=ctrl.control_id if ctrl else None,
        control_label=ctrl.label if ctrl else None,
        locators=list(ctrl.locators) if ctrl else [],
        input_value=val,
        note=note,
    )


def _generate_deterministic_for_context(
    ctx: FunctionalityTestContext,
    app_by_cat: dict[TestingCategory, CategoryApplicability],
    controls_by_id: dict[str, ControlNode],
    nfr_routes_covered: dict[str, set[str]],
) -> list[TestIntentV5]:
    """Source A: Generalized, evidence-grounded behavioral scenarios + route-budgeted NFR checks."""
    loc = ctx.local
    rel = ctx.relational
    route = loc.route_patterns[0] if loc.route_patterns else "/"
    intents: list[TestIntentV5] = []

    # 1. Multi-Field Form & Input Validation (strictly scoped to controls inside the same FormContainer)
    for fm in loc.forms:
        if not fm.input_control_ids:
            continue
        submit_ctrl = _pick_form_submit(fm, controls_by_id)
        if submit_ctrl is None:
            continue
        inputs = [controls_by_id[cid] for cid in fm.input_control_ids if cid in controls_by_id and controls_by_id[cid].authorized]
        if not inputs:
            continue
        form_dedup = fm.component_signature or fm.form_id

        # 1a. Empty required fields submission
        req_inputs = [c for c in inputs if c.required]
        if req_inputs or loc.capabilities.get("has_auth_signals"):
            steps = [_make_step(1, "navigate", route, note=f"Open {route}")]
            for c in inputs:
                if c.action_type == ActionType.FILL:
                    steps.append(_make_step(len(steps) + 1, "fill", route, c, val="", note=f"Leave '{c.label}' empty"))
            steps.append(_make_step(len(steps) + 1, "submit", route, submit_ctrl, note=f"Submit '{fm.title}' with empty fields"))
            tcat = TestingCategory.AUTHENTICATION if loc.capabilities.get("has_auth_signals") else TestingCategory.INPUT_VALIDATION
            intents.append(
                TestIntentV5(
                    scenario_signature=f"form|{form_dedup}|{tcat.value}|empty_submit",
                    title=f"Reject empty submission on {loc.functionality_name} ({fm.title})",
                    functionality_id=loc.functionality_id,
                    functionality_name=loc.functionality_name,
                    testing_category=tcat,
                    generation_source="deterministic",
                    technique="Boundary Value Analysis (Empty / Required Fields)",
                    target_route=route,
                    preconditions=list(loc.preconditions),
                    steps=steps,
                    oracles=[
                        OracleSpecV5(
                            oracle_level=OracleLevel.EXPLICIT_REQUIREMENT,
                            description="Form submission with empty required fields must be rejected via validation message, disabled submit, or HTTP 4xx.",
                            check_kind="validation_or_auth_rejection",
                            expected_signal="Inline validation message, HTML5 validity=false, disabled submit, or HTTP 400/401/422",
                            evidence_refs=[fm.form_id] + [c.control_id for c in req_inputs[:2]],
                        )
                    ],
                    evidence_refs=[fm.form_id],
                )
            )

        # 1b. Constraint-driven BVA across ALL distinct constrained fields (min, maxlength, pattern, email)
        for c in inputs:
            if "min" in c.constraints:
                try:
                    below_min = str(int(float(c.constraints["min"])) - 1)
                except Exception:
                    below_min = "-1"
                intents.append(
                    TestIntentV5(
                        scenario_signature=f"form|{form_dedup}|input_validation|bva_below_min|{c.label.lower()[:30]}",
                        title=f"Reject below-minimum value ({below_min}) for '{c.label}' on {loc.functionality_name}",
                        functionality_id=loc.functionality_id,
                        functionality_name=loc.functionality_name,
                        testing_category=TestingCategory.INPUT_VALIDATION,
                        generation_source="deterministic",
                        technique="Boundary Value Analysis (min - 1)",
                        target_route=route,
                        preconditions=list(loc.preconditions),
                        steps=[
                            _make_step(1, "navigate", route),
                            _make_step(2, "fill", route, c, val=below_min, note=f"Set '{c.label}' below min ({c.constraints['min']})"),
                            _make_step(3, "submit", route, submit_ctrl),
                        ],
                        oracles=[
                            OracleSpecV5(
                                oracle_level=OracleLevel.EXPLICIT_REQUIREMENT,
                                description=f"Field '{c.label}' declares min={c.constraints['min']}; value {below_min} must be rejected or clamped.",
                                check_kind="constraint_rejection",
                                expected_signal=f"Validation rejection or clamped value >= {c.constraints['min']}",
                                evidence_refs=[c.control_id],
                            )
                        ],
                        evidence_refs=[c.control_id],
                    )
                )
            if "maxlength" in c.constraints:
                try:
                    ml = int(c.constraints["maxlength"])
                    over_val = "A" * min(ml + 10, 300)
                except Exception:
                    ml, over_val = 50, "A" * 60
                intents.append(
                    TestIntentV5(
                        scenario_signature=f"form|{form_dedup}|input_validation|bva_maxlength|{c.label.lower()[:30]}",
                        title=f"Enforce maxlength={ml} on '{c.label}' ({loc.functionality_name})",
                        functionality_id=loc.functionality_id,
                        functionality_name=loc.functionality_name,
                        testing_category=TestingCategory.INPUT_VALIDATION,
                        generation_source="deterministic",
                        technique="Boundary Value Analysis (maxlength + 1)",
                        target_route=route,
                        preconditions=list(loc.preconditions),
                        steps=[
                            _make_step(1, "navigate", route),
                            _make_step(2, "fill", route, c, val=over_val, note=f"Input length > maxlength={ml}"),
                            _make_step(3, "submit", route, submit_ctrl),
                        ],
                        oracles=[
                            OracleSpecV5(
                                oracle_level=OracleLevel.EXPLICIT_REQUIREMENT,
                                description=f"Field '{c.label}' must truncate input to <= {ml} characters or reject submission.",
                                check_kind="maxlength_enforced",
                                expected_signal=f"input.value.length <= {ml} OR validation error",
                                evidence_refs=[c.control_id],
                            )
                        ],
                        evidence_refs=[c.control_id],
                    )
                )
            if "pattern" in c.constraints:
                intents.append(
                    TestIntentV5(
                        scenario_signature=f"form|{form_dedup}|input_validation|bva_pattern|{c.label.lower()[:30]}",
                        title=f"Reject pattern-violating input for '{c.label}' on {loc.functionality_name}",
                        functionality_id=loc.functionality_id,
                        functionality_name=loc.functionality_name,
                        testing_category=TestingCategory.INPUT_VALIDATION,
                        generation_source="deterministic",
                        technique="Pattern Constraint Violation",
                        target_route=route,
                        preconditions=list(loc.preconditions),
                        steps=[
                            _make_step(1, "navigate", route),
                            _make_step(2, "fill", route, c, val="INVALID_PATTERN_###@@@", note=f"Violate pattern={c.constraints['pattern']}"),
                            _make_step(3, "submit", route, submit_ctrl),
                        ],
                        oracles=[
                            OracleSpecV5(
                                oracle_level=OracleLevel.EXPLICIT_REQUIREMENT,
                                description=f"Field '{c.label}' enforces pattern={c.constraints['pattern']}; violating value must be rejected.",
                                check_kind="pattern_constraint_rejection",
                                expected_signal="HTML5 patternMismatch or validation rejection",
                                evidence_refs=[c.control_id],
                            )
                        ],
                        evidence_refs=[c.control_id],
                    )
                )
            if c.input_type == "email" and not loc.capabilities.get("has_auth_signals"):
                intents.append(
                    TestIntentV5(
                        scenario_signature=f"form|{form_dedup}|input_validation|invalid_email|{c.label.lower()[:30]}",
                        title=f"Reject malformed email format in '{c.label}' on {loc.functionality_name}",
                        functionality_id=loc.functionality_id,
                        functionality_name=loc.functionality_name,
                        testing_category=TestingCategory.INPUT_VALIDATION,
                        generation_source="deterministic",
                        technique="Equivalence Partitioning (Malformed Email)",
                        target_route=route,
                        preconditions=list(loc.preconditions),
                        steps=[
                            _make_step(1, "navigate", route),
                            _make_step(2, "fill", route, c, val="not-an-email@"),
                            _make_step(3, "submit", route, submit_ctrl),
                        ],
                        oracles=[
                            OracleSpecV5(
                                oracle_level=OracleLevel.EXPLICIT_REQUIREMENT,
                                description=f"Email input '{c.label}' must reject malformed address 'not-an-email@'.",
                                check_kind="email_format_rejection",
                                expected_signal="HTML5 typeMismatch / validation message / HTTP 4xx",
                                evidence_refs=[c.control_id],
                            )
                        ],
                        evidence_refs=[c.control_id],
                    )
                )

        # 1d. Valid-path form submission (Equivalence Partitioning valid class on non-auth, non-destructive forms)
        if not loc.capabilities.get("has_auth_signals") and len(inputs) >= 1:
            valid_steps = [_make_step(1, "navigate", route)]
            for c in inputs:
                if c.action_type == ActionType.FILL:
                    val = "qa.valid@example.com" if (c.input_type == "email" or "email" in c.label.lower()) else ("2" if (c.input_type == "number" or "min" in c.constraints) else "QA Valid Entry")
                    valid_steps.append(_make_step(len(valid_steps) + 1, "fill", route, c, val=val))
                elif c.action_type == ActionType.SELECT and (c.constraints.get("options") or []):
                    opts = c.constraints["options"]
                    valid_steps.append(_make_step(len(valid_steps) + 1, "select", route, c, val=str(opts[1] if len(opts) > 1 else opts[0])))
            valid_steps.append(_make_step(len(valid_steps) + 1, "submit", route, submit_ctrl, note=f"Submit valid inputs on '{fm.title}'"))
            intents.append(
                TestIntentV5(
                    scenario_signature=f"form|{form_dedup}|form|valid_submission",
                    title=f"Verify valid form submission acceptance on {loc.functionality_name} ({fm.title})",
                    functionality_id=loc.functionality_id,
                    functionality_name=loc.functionality_name,
                    testing_category=TestingCategory.FORM,
                    generation_source="deterministic",
                    technique="Equivalence Partitioning (Valid Input Class)",
                    target_route=route,
                    preconditions=list(loc.preconditions),
                    steps=valid_steps,
                    oracles=[
                        OracleSpecV5(
                            oracle_level=OracleLevel.STATE_TRANSITION,
                            description=f"Submitting valid inputs to '{fm.title}' is accepted without client validation errors or 5xx failures.",
                            check_kind="valid_form_acceptance",
                            expected_signal="No inline validation error, HTTP 2xx or expected state/confirmation update",
                            evidence_refs=[fm.form_id],
                        )
                    ],
                    evidence_refs=[fm.form_id],
                )
            )

        # 1c. Invalid credentials on Authentication form
        if loc.capabilities.get("has_auth_signals"):
            pw_c = next((c for c in inputs if c.input_type == "password" or "password" in c.label.lower()), None)
            usr_c = next((c for c in inputs if c != pw_c and c.action_type == ActionType.FILL), None)
            if pw_c and usr_c:
                intents.append(
                    TestIntentV5(
                        scenario_signature=f"form|{form_dedup}|authentication|invalid_credentials",
                        title=f"Reject invalid credentials on {loc.functionality_name}",
                        functionality_id=loc.functionality_id,
                        functionality_name=loc.functionality_name,
                        testing_category=TestingCategory.AUTHENTICATION,
                        generation_source="deterministic",
                        technique="Negative Authentication Testing",
                        target_route=route,
                        preconditions=list(loc.preconditions),
                        steps=[
                            _make_step(1, "navigate", route),
                            _make_step(2, "fill", route, usr_c, val="invalid_qa_user@example.invalid"),
                            _make_step(3, "fill", route, pw_c, val="WrongPass!999"),
                            _make_step(4, "submit", route, submit_ctrl),
                        ],
                        oracles=[
                            OracleSpecV5(
                                oracle_level=OracleLevel.EXPLICIT_REQUIREMENT,
                                description="Invalid credentials must be rejected (HTTP 401/403 or inline auth error) without granting authenticated session.",
                                check_kind="auth_rejection",
                                expected_signal="HTTP 401/403 OR visible authentication error AND remains unauthenticated",
                                evidence_refs=[fm.form_id, usr_c.control_id, pw_c.control_id],
                            )
                        ],
                        evidence_refs=[fm.form_id],
                    )
                )

    # 2. Generalized Standalone Input & Interactive State-Transition Scenarios (e.g., TodoMVC, Search, TextInput)
    standalone_inputs = [c for c in loc.controls if c.authorized and c.action_type == ActionType.FILL and c.form_id is None]
    filter_ctrls = [c for c in loc.controls if c.authorized and c.action_type == ActionType.CLICK and _FILTER_TAB_RE.search(c.label)]
    for si in standalone_inputs[:1]:
        is_search = bool(re.search(r"\b(search|filter|query|find)\b", si.label, re.I))
        if is_search:
            intents.append(
                TestIntentV5(
                    scenario_signature=f"{loc.functionality_id}|functional|standalone_search_metamorphic|{si.control_id}",
                    title=f"Verify search/filter input '{si.label}' updates visible results and clears cleanly on {loc.functionality_name}",
                    functionality_id=loc.functionality_id,
                    functionality_name=loc.functionality_name,
                    testing_category=TestingCategory.FUNCTIONAL,
                    generation_source="deterministic",
                    technique="Metamorphic Search & Clear Relation",
                    target_route=route,
                    preconditions=list(loc.preconditions),
                    steps=[
                        _make_step(1, "navigate", route),
                        _make_step(2, "fill", route, si, val="qa_nonexistent_query_xyz"),
                        _make_step(3, "press_enter", route, si),
                        _make_step(4, "fill", route, si, val="", note="Clear search query"),
                        _make_step(5, "press_enter", route, si),
                    ],
                    oracles=[
                        OracleSpecV5(
                            oracle_level=OracleLevel.METAMORPHIC_RELATION,
                            description="Entering a narrow query reduces/updates displayed items, and clearing the query restores the baseline listing.",
                            check_kind="search_clear_metamorphic_invariant",
                            expected_signal="Filtered result count <= baseline count; clearing query restores baseline count",
                            evidence_refs=[si.control_id],
                        )
                    ],
                    evidence_refs=[si.control_id],
                )
            )
        else:
            # Generalized standalone text entry (do NOT assume it creates a list item unless supporting state/filter controls exist!)
            has_state_filters = len(filter_ctrls) >= 2
            steps = [
                _make_step(1, "navigate", route),
                _make_step(2, "fill", route, si, val="QA Interactive Entry 1"),
                _make_step(3, "press_enter", route, si, note="Submit standalone input via Enter"),
            ]
            oracles: list[OracleSpecV5] = []
            if has_state_filters:
                # Supporting state-filter controls (e.g. All/Active/Completed) provide observable state-transition evidence
                steps.append(_make_step(4, "click", route, filter_ctrls[1], note=f"Switch state view via '{filter_ctrls[1].label}'"))
                oracles.append(
                    OracleSpecV5(
                        oracle_level=OracleLevel.STATE_TRANSITION,
                        description=f"Submitting input via '{si.label}' and switching state filter '{filter_ctrls[1].label}' updates the rendered view state consistently.",
                        check_kind="input_and_filter_state_transition",
                        expected_signal="Entered text appears in DOM and filter transition updates active view without errors",
                        evidence_refs=[si.control_id, filter_ctrls[1].control_id],
                    )
                )
            elif loc.observable_outcomes:
                oracles.append(
                    OracleSpecV5(
                        oracle_level=OracleLevel.STATE_TRANSITION,
                        description=f"Submitting input in '{si.label}' triggers an observable DOM/state update.",
                        check_kind="standalone_input_dom_update",
                        expected_signal="Observable DOM update reflects submitted input with 0 errors",
                        evidence_refs=[si.control_id],
                    )
                )
            intents.append(
                TestIntentV5(
                    scenario_signature=f"{loc.functionality_id}|functional|standalone_input_flow|{si.control_id}",
                    title=f"Verify standalone input submission & state update via '{si.label}' on {loc.functionality_name}",
                    functionality_id=loc.functionality_id,
                    functionality_name=loc.functionality_name,
                    testing_category=TestingCategory.STATE if has_state_filters else TestingCategory.FUNCTIONAL,
                    generation_source="deterministic",
                    technique="Stateful Input & Transition Verification" if has_state_filters else "Standalone Input Exploratory Flow",
                    target_route=route,
                    preconditions=list(loc.preconditions),
                    steps=steps,
                    oracles=oracles,
                    evidence_refs=[si.control_id],
                )
            )

    # 3. Evidence-Grounded Cross-Component Consistency (ONLY when distinct dedicated cart OR detail view exists!)
    cart_btn = next((c for c in loc.controls if c.authorized and re.search(r"add to (cart|basket)", c.label, re.I)), None)
    cart_neighbor = next(
        (
            nb for nb in rel.connected_functionalities
            if any(_CART_VIEW_RE.search(rp) and rp != route for rp in nb.route_patterns)
        ),
        None,
    )
    if cart_btn and cart_neighbor and loc.capabilities.get("has_distinct_cart_view"):
        cart_route = next(rp for rp in cart_neighbor.route_patterns if _CART_VIEW_RE.search(rp) and rp != route)
        intents.append(
            TestIntentV5(
                scenario_signature=f"{loc.functionality_id}|data_integrity|cross_component_cart|{cart_route}",
                title=f"Verify item identity & price consistency from {loc.functionality_name} to {cart_neighbor.functionality_name}",
                functionality_id=loc.functionality_id,
                functionality_name=loc.functionality_name,
                testing_category=TestingCategory.DATA_INTEGRITY,
                generation_source="deterministic",
                technique="Cross-Component Data Consistency (Catalog -> Cart)",
                target_route=route,
                related_routes=[cart_route],
                preconditions=list(rel.upstream_preconditions),
                steps=[
                    _make_step(1, "navigate", route, note="Capture item title & price on source view"),
                    _make_step(2, "click", route, cart_btn, note="Add item to cart"),
                    _make_step(3, "navigate", cart_route, note="Open dedicated cart/basket view"),
                ],
                oracles=[
                    OracleSpecV5(
                        oracle_level=OracleLevel.CROSS_COMPONENT_CONSISTENCY,
                        description=f"Item name and unit price on {route} must match the entry rendered on dedicated cart view {cart_route}.",
                        check_kind="cross_route_item_price_consistency",
                        expected_signal="Cart view renders matching item title, quantity >= 1, and identical unit price",
                        evidence_refs=[cart_btn.control_id, cart_neighbor.functionality_id],
                    )
                ],
                evidence_refs=[cart_btn.control_id, cart_neighbor.functionality_id],
            )
        )

    # 3b. Catalog -> Item Detail consistency (works on Books to Scrape, SauceDemo, AutomationExercise!)
    detail_neighbor = next(
        (
            nb for nb in rel.connected_functionalities
            if any(_DETAIL_VIEW_RE.search(rp) and rp != route for rp in nb.route_patterns)
        ),
        None,
    )
    detail_link = next((c for c in loc.controls if c.authorized and c.href and _DETAIL_VIEW_RE.search(c.href)), None)
    if detail_neighbor and detail_link and loc.capabilities.get("has_detail_neighbor"):
        detail_route = next(rp for rp in detail_neighbor.route_patterns if _DETAIL_VIEW_RE.search(rp) and rp != route)
        intents.append(
            TestIntentV5(
                scenario_signature=f"{loc.functionality_id}|data_integrity|catalog_to_detail|{detail_route}",
                title=f"Verify item title & price consistency from {loc.functionality_name} to {detail_neighbor.functionality_name}",
                functionality_id=loc.functionality_id,
                functionality_name=loc.functionality_name,
                testing_category=TestingCategory.DATA_INTEGRITY,
                generation_source="deterministic",
                technique="Cross-Component Data Consistency (Catalog -> Detail)",
                target_route=route,
                related_routes=[detail_route],
                preconditions=list(loc.preconditions),
                steps=[
                    _make_step(1, "navigate", route, note="Capture listing card title & price"),
                    _make_step(2, "click", route, detail_link, note=f"Open detail view via '{detail_link.label}'"),
                ],
                oracles=[
                    OracleSpecV5(
                        oracle_level=OracleLevel.CROSS_COMPONENT_CONSISTENCY,
                        description=f"Item title and price shown on {route} must match the detail view {detail_route}.",
                        check_kind="cross_route_detail_consistency",
                        expected_signal="Detail page heading and displayed price match selected catalog card",
                        evidence_refs=[detail_link.control_id, detail_neighbor.functionality_id],
                    )
                ],
                evidence_refs=[detail_link.control_id, detail_neighbor.functionality_id],
            )
        )

    # 4. Sorting Monotonicity Invariant
    sort_ctrl = next((c for c in loc.controls if c.authorized and c.action_type == ActionType.SELECT and len(c.constraints.get("options") or []) >= 2), None)
    if sort_ctrl and loc.capabilities.get("has_search_or_sort"):
        intents.append(
            TestIntentV5(
                scenario_signature=f"{loc.functionality_id}|business_logic|sort_invariant|{sort_ctrl.control_id}",
                title=f"Verify sorting order invariant via '{sort_ctrl.label}' on {loc.functionality_name}",
                functionality_id=loc.functionality_id,
                functionality_name=loc.functionality_name,
                testing_category=TestingCategory.BUSINESS_LOGIC,
                generation_source="deterministic",
                technique="Metamorphic / Monotonicity Invariant",
                target_route=route,
                preconditions=list(loc.preconditions),
                steps=[
                    _make_step(1, "navigate", route),
                    _make_step(2, "select", route, sort_ctrl, val=str((sort_ctrl.constraints.get("options") or [""])[1]), note="Apply sort option"),
                ],
                oracles=[
                    OracleSpecV5(
                        oracle_level=OracleLevel.INVARIANT,
                        description="Rendered item sequence must satisfy numeric/alphabetical monotonicity without losing or duplicating items.",
                        check_kind="sort_order_monotonicity",
                        expected_signal="Adjacent item keys strictly follow selected sort direction and item count is invariant",
                        evidence_refs=[sort_ctrl.control_id],
                    )
                ],
                evidence_refs=[sort_ctrl.control_id],
            )
        )

    # 4b. API Contract & Response Verification (when backend JSON APIs were observed on this functionality)
    if loc.apis:
        ep = loc.apis[0]
        api_btn = next(
            (c for c in loc.controls if c.authorized and c.action_type == ActionType.CLICK and c.mutation_risk != MutationRisk.DESTRUCTIVE and not _CHROME_OR_COOKIE_BTN_RE.search(c.label)),
            None,
        )
        api_steps = [_make_step(1, "navigate", route, note=f"Observe API {ep.method} {ep.endpoint_pattern}")]
        if api_btn:
            api_steps.append(_make_step(2, "click", route, api_btn, note=f"Trigger interaction linked to {ep.endpoint_pattern}"))
        intents.append(
            TestIntentV5(
                scenario_signature=f"{loc.functionality_id}|asynchronous|api_contract|{ep.endpoint_pattern}",
                title=f"Verify API-UI data contract for {ep.method} {ep.endpoint_pattern} on {loc.functionality_name}",
                functionality_id=loc.functionality_id,
                functionality_name=loc.functionality_name,
                testing_category=TestingCategory.ASYNCHRONOUS,
                generation_source="deterministic",
                technique="API-UI Response Contract Verification",
                target_route=route,
                preconditions=list(loc.preconditions),
                steps=api_steps,
                oracles=[
                    OracleSpecV5(
                        oracle_level=OracleLevel.API_UI_CONSISTENCY,
                        description=f"{ep.method} {ep.endpoint_pattern} returns valid response matching rendered UI content.",
                        check_kind="api_ui_sync_after_async",
                        expected_signal=f"HTTP 2xx from {ep.endpoint_pattern} with schema keys consistent with UI",
                        evidence_refs=[ep.exchange_id],
                    )
                ],
                evidence_refs=[ep.exchange_id],
            )
        )

    # 5. Multi-Step Workflow Scenario (from observed Phase 1 workflows)
    wf_app = app_by_cat.get(TestingCategory.WORKFLOW)
    if wf_app and wf_app.applicability == "applicable" and wf_app.execution_readiness == "ready":
        best_wf = next((w for w in loc.workflows if len(w.route_sequence) >= 2 and w.status == "completed"), None)
        if best_wf:
            wf_steps = [_make_step(idx + 1, "navigate", rp, note=f"Workflow route step {idx + 1}") for idx, rp in enumerate(best_wf.route_sequence[:4])]
            intents.append(
                TestIntentV5(
                    scenario_signature=f"wf|{best_wf.workflow_id}|workflow_regression",
                    title=f"Verify end-to-end workflow '{best_wf.name}' ({' -> '.join(best_wf.route_sequence[:3])})",
                    functionality_id=loc.functionality_id,
                    functionality_name=loc.functionality_name,
                    testing_category=TestingCategory.WORKFLOW,
                    generation_source="deterministic",
                    technique="Multi-Step Workflow Regression",
                    target_route=best_wf.route_sequence[0],
                    related_routes=list(best_wf.route_sequence[1:]),
                    preconditions=list(best_wf.preconditions),
                    steps=wf_steps,
                    oracles=[
                        OracleSpecV5(
                            oracle_level=OracleLevel.STATE_TRANSITION,
                            description=f"Workflow reaches expected target state '{best_wf.route_sequence[-1]}' cleanly without runtime errors.",
                            check_kind="workflow_route_progression",
                            expected_signal=f"Successful progression across {' -> '.join(best_wf.route_sequence[:3])}",
                            evidence_refs=[best_wf.workflow_id],
                        )
                    ],
                    evidence_refs=[best_wf.workflow_id],
                )
            )

    # 6. Route-Level Budgeted Non-Functional Checks (max 1 per unique route for Recovery & Responsive!)
    rec_app = app_by_cat.get(TestingCategory.RECOVERY)
    if rec_app and rec_app.applicability == "applicable" and rec_app.execution_readiness == "ready" and route not in nfr_routes_covered["recovery"]:
        nfr_routes_covered["recovery"].add(route)
        intents.append(
            TestIntentV5(
                scenario_signature=f"route|{route}|recovery|reload_persistence",
                title=f"Verify state & session recovery after page reload on {route} ({loc.functionality_name})",
                functionality_id=loc.functionality_id,
                functionality_name=loc.functionality_name,
                testing_category=TestingCategory.RECOVERY,
                generation_source="deterministic",
                technique="Page Reload & Session Persistence Recovery",
                target_route=route,
                preconditions=list(loc.preconditions),
                steps=[_make_step(1, "navigate", route), _make_step(2, "reload", route)],
                oracles=[
                    OracleSpecV5(
                        oracle_level=OracleLevel.METAMORPHIC_RELATION,
                        description="Reloading the route preserves auth/session state and renders the same structural view without errors.",
                        check_kind="reload_state_invariant",
                        expected_signal="Same route/auth state preserved after reload with 0 console/5xx errors",
                        evidence_refs=[loc.functionality_id],
                    )
                ],
                evidence_refs=[loc.functionality_id],
            )
        )

    resp_app = app_by_cat.get(TestingCategory.RESPONSIVE)
    if resp_app and resp_app.applicability == "applicable" and resp_app.execution_readiness == "ready" and route not in nfr_routes_covered["responsive"]:
        nfr_routes_covered["responsive"].add(route)
        intents.append(
            TestIntentV5(
                scenario_signature=f"route|{route}|responsive|mobile_overflow",
                title=f"Verify mobile viewport layout & no horizontal overflow on {route}",
                functionality_id=loc.functionality_id,
                functionality_name=loc.functionality_name,
                testing_category=TestingCategory.RESPONSIVE,
                generation_source="deterministic",
                technique="Responsive Viewport Boundary (375x812)",
                target_route=route,
                preconditions=list(loc.preconditions),
                steps=[_make_step(1, "set_viewport", route, val="375x812"), _make_step(2, "navigate", route)],
                oracles=[
                    OracleSpecV5(
                        oracle_level=OracleLevel.INVARIANT,
                        description="Primary interactive controls remain visible without severe horizontal overflow (scrollWidth <= innerWidth + 12).",
                        check_kind="no_horizontal_overflow",
                        expected_signal="document.documentElement.scrollWidth <= window.innerWidth + 12",
                        evidence_refs=[loc.functionality_id],
                    )
                ],
                evidence_refs=[loc.functionality_id],
            )
        )

    return intents


def _generate_knowledge_driven_for_context(
    ctx: FunctionalityTestContext,
    app_by_cat: dict[TestingCategory, CategoryApplicability],
    rag: DualRAGRetrieverV5,
    controls_by_id: dict[str, ControlNode],
    nfr_routes_covered: dict[str, set[str]],
) -> tuple[list[TestIntentV5], dict[str, list[RetrievedKBHitV5]]]:
    """Source B: Relevance-driven Dual-RAG generation (no truncation starvation; supports joint TKB+HKB fusion!)."""
    loc = ctx.local
    route = loc.route_patterns[0] if loc.route_patterns else "/"
    intents: list[TestIntentV5] = []
    retrieved_map: dict[str, list[RetrievedKBHitV5]] = {}

    behavioral_cats = [
        TestingCategory.AUTHENTICATION,
        TestingCategory.FUNCTIONAL,
        TestingCategory.INPUT_VALIDATION,
        TestingCategory.BUSINESS_LOGIC,
        TestingCategory.DATA_INTEGRITY,
        TestingCategory.WORKFLOW,
        TestingCategory.STATE,
        TestingCategory.ASYNCHRONOUS,
        TestingCategory.ERROR_HANDLING,
        TestingCategory.SECURITY,
        TestingCategory.ACCESSIBILITY,
    ]
    ready_cats = [
        cat for cat in behavioral_cats
        if cat in app_by_cat and app_by_cat[cat].applicability == "applicable" and app_by_cat[cat].execution_readiness == "ready"
    ]
    exploratory_probe_emitted = False

    first_form = next((f for f in loc.forms if f.input_control_ids), None)
    first_input = next((c for c in loc.controls if c.authorized and c.action_type == ActionType.FILL and c.region != "footer"), None)
    email_input = next((c for c in loc.controls if c.authorized and c.action_type == ActionType.FILL and (c.input_type == "email" or "email" in c.label.lower())), None)
    first_submit = _pick_form_submit(first_form, controls_by_id) if first_form else None
    first_btn = next(
        (
            c for c in loc.controls
            if c.authorized and c.action_type == ActionType.CLICK
            and c.mutation_risk != MutationRisk.DESTRUCTIVE
            and c.region not in ("header", "nav", "footer")
            and not _CHROME_OR_COOKIE_BTN_RE.search(c.label)
        ),
        None,
    )

    for cat in ready_cats:
        # Cap accessibility to 1 per unique route so it stays meaningful without dominating the plan
        if cat == TestingCategory.ACCESSIBILITY:
            if route in nfr_routes_covered["accessibility"]:
                continue
            nfr_routes_covered["accessibility"].add(route)

        t_hits, d_hits = rag.retrieve(ctx, cat, top_k_testing=2, top_k_defects=2)
        if not t_hits and not d_hits:
            continue
        retrieved_map[cat.value] = t_hits + d_hits

        # Joint Dual-RAG Fusion: when both TKB methodology & HKB defect pattern are strongly relevant (>= 0.42),
        # synthesize a joint scenario combining methodology + defect trigger, PLUS keep top distinct hit!
        selected_bundles: list[tuple[RetrievedKBHitV5, RetrievedKBHitV5 | None]] = []
        top_t = t_hits[0] if t_hits else None
        top_d = d_hits[0] if d_hits else None
        if top_t and top_d and top_t.score >= 0.40 and top_d.score >= 0.40:
            selected_bundles.append((top_t, top_d))
        else:
            # Relevance-driven selection across BOTH pools (no TKB-first truncation starvation!)
            merged = sorted(t_hits + d_hits, key=lambda h: h.score, reverse=True)
            if merged:
                selected_bundles.append((merged[0], None))

        for primary_hit, partner_hit in selected_bundles:
            entry = primary_hit.entry
            partner = partner_hit.entry if partner_hit else None
            kb_refs = [entry.entry_id] + ([partner.entry_id] if partner else [])
            # Prefer concrete vector from defect pattern if partner exists, else primary
            vec_src = (partner.concrete_test_vectors[0] if (partner and partner.concrete_test_vectors) else (entry.concrete_test_vectors[0] if entry.concrete_test_vectors else None))
            vec_payload = str(vec_src.get("input") or vec_src.get("vector") or vec_src.get("value") or "") if isinstance(vec_src, dict) else ""
            vec_name = str(vec_src.get("case") or vec_src.get("name") or entry.testing_technique or entry.title)[:45] if isinstance(vec_src, dict) else (entry.testing_technique or entry.title)[:45]

            steps: list[TestStepV5] = [_make_step(1, "navigate", route)]
            target_cid = "page"
            oracles: list[OracleSpecV5] = []

            if cat in (TestingCategory.INPUT_VALIDATION, TestingCategory.SECURITY) and first_input:
                is_email_vec = "email" in vec_payload.lower() or "email" in vec_name.lower()
                chosen_input = email_input if (is_email_vec and email_input) else first_input
                payload = ("   " if cat == TestingCategory.INPUT_VALIDATION else "qa_probe'\"<>") if (is_email_vec and not email_input) else (vec_payload or ("qa_probe'\"<>" if cat == TestingCategory.SECURITY else "   "))
                steps.append(_make_step(2, "fill", route, chosen_input, val=payload, note=f"Dual-RAG vector ({'+'.join(kb_refs)}): {vec_name}"))
                if first_submit and chosen_input.form_id == first_submit.form_id:
                    steps.append(_make_step(3, "submit", route, first_submit))
                elif chosen_input.form_id is None:
                    steps.append(_make_step(3, "press_enter", route, chosen_input))
                target_cid = chosen_input.control_id
                if cat == TestingCategory.SECURITY:
                    oracles.append(
                        OracleSpecV5(
                            oracle_level=OracleLevel.INVARIANT,
                            description="Reflected/stored input renders as escaped text, never executing scripts or injecting active DOM nodes.",
                            check_kind="no_xss_execution_escaped_output",
                            expected_signal="0 injected script/onerror nodes and 0 unexpected alert dialogs",
                            evidence_refs=kb_refs + [chosen_input.control_id],
                        )
                    )
                elif chosen_input.required or chosen_input.constraints or chosen_input.input_type == "email":
                    chk_txt = (partner.oracle_checks[0] if (partner and partner.oracle_checks) else (entry.oracle_checks[0] if entry.oracle_checks else entry.expected_behavior))[:180]
                    oracles.append(
                        OracleSpecV5(
                            oracle_level=OracleLevel.EXPLICIT_REQUIREMENT,
                            description=chk_txt,
                            check_kind="graceful_input_handling",
                            expected_signal=entry.expected_behavior[:160],
                            evidence_refs=kb_refs + [chosen_input.control_id],
                        )
                    )
            elif cat == TestingCategory.AUTHENTICATION:
                if not (first_form and first_submit and loc.capabilities.get("has_auth_signals")):
                    continue
                target_cid = first_form.component_signature or first_form.form_id
                for icid in first_form.input_control_ids:
                    ic = controls_by_id.get(icid)
                    if ic and ic.authorized and ic.action_type == ActionType.FILL:
                        val = "WrongPass!999" if (ic.input_type == "password" or "password" in ic.label.lower()) else (vec_payload or "invalid_kb_user@example.invalid")
                        steps.append(_make_step(len(steps) + 1, "fill", route, ic, val=val))
                steps.append(_make_step(len(steps) + 1, "submit", route, first_submit))
                oracles.append(
                    OracleSpecV5(
                        oracle_level=OracleLevel.EXPLICIT_REQUIREMENT,
                        description=(partner.oracle_checks[0] if (partner and partner.oracle_checks) else (entry.oracle_checks[0] if entry.oracle_checks else "Authentication failure handled securely."))[:180],
                        check_kind="auth_rejection",
                        expected_signal=entry.expected_behavior[:160],
                        evidence_refs=kb_refs + [first_form.form_id],
                    )
                )
            elif cat == TestingCategory.ACCESSIBILITY and loc.controls:
                c0 = next((c for c in loc.controls if c.authorized and c.region != "footer" and not _CHROME_OR_COOKIE_BTN_RE.search(c.label)), None)
                if c0 is None:
                    continue
                steps.append(_make_step(2, "assert", route, c0, note="Inspect ARIA roles, labels, and keyboard focusability"))
                target_cid = c0.control_id
                oracles.append(
                    OracleSpecV5(
                        oracle_level=OracleLevel.INVARIANT,
                        description="Interactive controls expose non-empty accessible names and keyboard focusability.",
                        check_kind="accessible_name_and_focus_invariant",
                        expected_signal="Non-generic accessible name and valid focus ring",
                        evidence_refs=kb_refs + [c0.control_id],
                    )
                )
            elif cat == TestingCategory.ASYNCHRONOUS and (first_btn or loc.apis):
                if first_btn:
                    steps.append(_make_step(2, "click", route, first_btn, note=f"Trigger async operation ({'+'.join(kb_refs)})"))
                    target_cid = first_btn.control_id
                oracles.append(
                    OracleSpecV5(
                        oracle_level=OracleLevel.API_UI_CONSISTENCY if loc.apis else OracleLevel.STATE_TRANSITION,
                        description=(entry.oracle_checks[0] if entry.oracle_checks else entry.expected_behavior)[:180],
                        check_kind="api_ui_sync_after_async" if loc.apis else "async_ui_settle",
                        expected_signal=entry.expected_behavior[:160],
                        evidence_refs=kb_refs + [loc.functionality_id],
                    )
                )
            elif first_btn and not exploratory_probe_emitted:
                # Cap generic exploratory button probes to 1 per functionality so they never flood the plan!
                exploratory_probe_emitted = True
                steps.append(_make_step(2, "click", route, first_btn, note=f"KB exploratory probe ({entry.entry_id}): {vec_name}"))
                target_cid = first_btn.control_id
                partner = None  # single-source exploratory probe — do NOT claim Dual-RAG fusion without distinct joint elements!
                kb_refs = [entry.entry_id]
            else:
                continue

            # Genuine Dual-RAG semantic fusion: only claim fusion when BOTH TKB methodology AND HKB defect vector/oracle contributed!
            genuinely_fused = bool(
                partner is not None
                and len(oracles) >= 1
                and (bool(partner.concrete_test_vectors) or bool(partner.oracle_checks))
            )
            if not genuinely_fused and partner is not None:
                # Honest single-source attribution when partner did not change steps/inputs/oracles
                kb_refs = [entry.entry_id]
                partner = None
            fusion_detail = (
                f"TKB({entry.entry_id}: {entry.testing_technique}) + HKB({partner.entry_id}: {partner.category} trigger/oracle)"
                if genuinely_fused and partner is not None
                else ""
            )
            joint_tag = "Dual-RAG Fused" if genuinely_fused else entry.defect_layer
            title_core = f"{entry.title[:36]} + {partner.title[:28]}" if (genuinely_fused and partner) else entry.title[:52]
            sig_prefix = f"form|{first_form.component_signature}" if (cat == TestingCategory.AUTHENTICATION and first_form and first_form.component_signature) else loc.functionality_id
            intents.append(
                TestIntentV5(
                    scenario_signature=f"{sig_prefix}|{cat.value}|kb_{'_'.join(kb_refs)}|{target_cid}",
                    title=f"[{joint_tag}] {title_core} on {loc.functionality_name}",
                    functionality_id=loc.functionality_id,
                    functionality_name=loc.functionality_name,
                    testing_category=cat,
                    generation_source="knowledge_driven",
                    technique=(f"{entry.testing_technique} + {partner.category}" if (genuinely_fused and partner) else (entry.testing_technique or entry.title))[:60],
                    target_route=route,
                    preconditions=list(loc.preconditions),
                    steps=steps,
                    oracles=oracles,
                    kb_references=kb_refs,
                    dual_rag_fusion_detail=fusion_detail,
                    evidence_refs=kb_refs + [loc.functionality_id],
                )
            )
    return intents, retrieved_map


async def generate_llm_contextual_scenarios(
    model: ApplicationModelV5,
    contexts: list[FunctionalityTestContext],
    controls_by_id: dict[str, ControlNode],
    llm: HybridLLMClient,
    max_scenarios: int = 4,
) -> tuple[list[TestIntentV5], dict[str, Any]]:
    """Source C: Bounded 1-call Hybrid LLM generator for contextual & cross-functionality scenarios."""
    if not llm.enabled or not contexts:
        return [], {"invoked": False, "accepted": 0, "rejected": 0}

    valid_func_ids = {c.local.functionality_id: c for c in contexts}
    valid_routes = {t.route_pattern for t in model.templates}

    digest = {
        "domain": model.domain,
        "architecture": model.architecture,
        "functionalities": [
            {
                "functionality_id": c.local.functionality_id,
                "name": c.local.functionality_name,
                "category": c.local.functionality_category,
                "route": c.local.route_patterns[0] if c.local.route_patterns else "/",
                "behavior_invariants": c.local.behavior_profile.candidate_invariants[:3] if c.local.behavior_profile else [],
                "controls": [
                    {"control_id": ctrl.control_id, "label": ctrl.label, "action": ctrl.action_type.value}
                    for ctrl in c.local.controls[:8]
                    if ctrl.authorized and ctrl.mutation_risk != MutationRisk.DESTRUCTIVE and not _CHROME_OR_COOKIE_BTN_RE.search(ctrl.label)
                ],
                "connected_to": [nb.functionality_name for nb in c.relational.connected_functionalities[:4]],
                "entities": [e.name for e in c.local.entities[:4]],
            }
            for c in contexts[:10]
        ],
    }
    sys_p = (
        f"You are a senior QA test architect. Given observed web application functionalities, behavior invariants, controls, and relationships, "
        f"propose up to {max_scenarios} high-value contextual or cross-functionality test scenarios (NEVER trivial cookie/banner clicks). "
        f"Return ONLY a JSON object with key 'scenarios' (list of objects with keys: 'functionality_id', 'title', "
        f"'testing_category' (functional|workflow|state|business_logic|data_integrity|input_validation|error_handling|security), "
        f"'technique', 'control_id', 'input_value', 'oracle_level' (invariant|metamorphic_relation|cross_component_consistency|state_transition|explicit_requirement), "
        f"'oracle_description', 'expected_signal'). "
        f"STRICT RULE: Use ONLY exact functionality_id and control_id values provided in the input."
    )
    res, rec = await asyncio.to_thread(llm._call_sync, "phase2_contextual_scenario_generation", sys_p, digest)
    if not isinstance(res, dict) or not isinstance(res.get("scenarios"), list):
        return [], {
            "invoked": True,
            "provider": rec.provider if rec else "none",
            "model": rec.model if rec else "none",
            "llm_status": rec.status if rec else "failed",
            "error_message": rec.error_message if rec else "no_response",
            "generated_raw": 0,
            "passed_grounding": 0,
            "rejected_at_grounding": 0,
            "passed_final_validation": 0,
            "rejected_at_validation": 0,
            "accepted": 0,
            "rejected": 0,
        }

    raw_list = res["scenarios"][: max_scenarios + 2]
    accepted_intents: list[TestIntentV5] = []
    rejected_grounding = 0
    for item in raw_list:
        if not isinstance(item, dict):
            rejected_grounding += 1
            continue
        fid = str(item.get("functionality_id") or "")
        cid = str(item.get("control_id") or "")
        if fid not in valid_func_ids or cid not in controls_by_id:
            rejected_grounding += 1
            continue
        ctx = valid_func_ids[fid]
        ctrl = controls_by_id[cid]
        route = ctx.local.route_patterns[0] if ctx.local.route_patterns else "/"
        if route not in valid_routes and valid_routes:
            rejected_grounding += 1
            continue
        try:
            tcat = TestingCategory(str(item.get("testing_category") or "functional").lower())
        except Exception:
            tcat = TestingCategory.FUNCTIONAL
        try:
            olvl = OracleLevel(str(item.get("oracle_level") or "invariant").lower())
        except Exception:
            olvl = OracleLevel.INVARIANT

        act = "fill" if ctrl.action_type == ActionType.FILL else ("select" if ctrl.action_type == ActionType.SELECT else "click")
        val = str(item.get("input_value")) if item.get("input_value") is not None else None
        related = [nb.route_patterns[0] for nb in ctx.relational.connected_functionalities[:2] if nb.route_patterns and nb.route_patterns[0] != route]
        intent = TestIntentV5(
            scenario_signature=f"{fid}|{tcat.value}|llm|{cid}|{str(item.get('technique') or 'ctx')[:20].lower()}",
            title=str(item.get("title") or f"Contextual test on {ctx.local.functionality_name}")[:90],
            functionality_id=fid,
            functionality_name=ctx.local.functionality_name,
            testing_category=tcat,
            generation_source="llm_assisted",
            technique=str(item.get("technique") or "LLM Contextual Reasoning")[:60],
            target_route=route,
            related_routes=related,
            preconditions=list(ctx.relational.upstream_preconditions),
            steps=[
                _make_step(1, "navigate", route),
                _make_step(2, act, route, ctrl, val=val, note="LLM-proposed contextual action"),
            ],
            oracles=[
                OracleSpecV5(
                    oracle_level=olvl,
                    description=str(item.get("oracle_description") or "Verify expected contextual behavior.")[:200],
                    check_kind="llm_grounded_behavioral_oracle",
                    expected_signal=str(item.get("expected_signal") or "Observable state/data invariant holds")[:160],
                    evidence_refs=[fid, cid],
                )
            ],
            evidence_refs=[fid, cid],
        )
        accepted_intents.append(intent)

    if rec is not None:
        if accepted_intents:
            rec.accepted = True
            rec.changes_applied = [f"generated_llm_scenarios:{len(accepted_intents)}"]
        else:
            rec.status = "schema_rejected"
            rec.rejected_reason = f"all_{rejected_grounding}_proposals_ungrounded"

    return accepted_intents, {
        "invoked": True,
        "provider": rec.provider if rec else "none",
        "model": rec.model if rec else "none",
        "llm_status": rec.status if rec else "succeeded",
        "error_message": rec.error_message if rec else None,
        "generated_raw": len(raw_list),
        "passed_grounding": len(accepted_intents),
        "rejected_at_grounding": rejected_grounding,
        "passed_final_validation": 0,
        "rejected_at_validation": 0,
        "accepted": len(accepted_intents),
        "rejected": rejected_grounding,
    }


async def generate_all_candidates(
    model: ApplicationModelV5,
    contexts: list[FunctionalityTestContext],
    rag: DualRAGRetrieverV5,
    mode: str = "deterministic",
    llm: HybridLLMClient | None = None,
) -> tuple[list[CategoryApplicability], list[TestIntentV5], list[TestIntentV5], dict[str, list[RetrievedKBHitV5]], dict[str, Any]]:
    """Run Applicability -> 3-Source Generation (with Route-Level NFR Budgeting) -> Feasibility & Oracle Validation."""
    controls_by_id = {c.control_id: c for c in model.controls}
    all_applicability: list[CategoryApplicability] = []
    raw_intents: list[TestIntentV5] = []
    all_kb_hits: dict[str, list[RetrievedKBHitV5]] = {}
    nfr_routes_covered: dict[str, set[str]] = {"recovery": set(), "responsive": set(), "accessibility": set()}

    for ctx in contexts:
        app_rows = evaluate_applicability_for_context(ctx)
        all_applicability.extend(app_rows)
        app_by_cat = {r.category: r for r in app_rows}

        raw_intents.extend(_generate_deterministic_for_context(ctx, app_by_cat, controls_by_id, nfr_routes_covered))
        kb_intents, kb_hits = _generate_knowledge_driven_for_context(ctx, app_by_cat, rag, controls_by_id, nfr_routes_covered)
        raw_intents.extend(kb_intents)
        for k, v in kb_hits.items():
            all_kb_hits[f"{ctx.local.functionality_id}:{k}"] = v

    llm_summary: dict[str, Any] = {"invoked": False, "accepted": 0, "rejected": 0}
    if mode == "hybrid" and llm and llm.enabled:
        llm_intents, llm_summary = await generate_llm_contextual_scenarios(model, contexts, controls_by_id, llm)
        raw_intents.extend(llm_intents)

    ctx_by_fid = {c.local.functionality_id: c for c in contexts}
    seen_sigs: set[str] = set()
    feasible_intents: list[TestIntentV5] = []
    rejected_intents: list[TestIntentV5] = []

    for intent in raw_intents:
        if intent.scenario_signature in seen_sigs:
            continue
        seen_sigs.add(intent.scenario_signature)
        ctx = ctx_by_fid.get(intent.functionality_id)
        if ctx is None:
            intent.static_feasible = False
            intent.feasible = False
            intent.feasibility_reason = "unknown_functionality_id"
            rejected_intents.append(intent)
            continue
        validated = validate_feasibility_and_oracles(intent, ctx, controls_by_id, model=model)
        if validated.feasible:
            feasible_intents.append(validated)
        else:
            rejected_intents.append(validated)

    if llm_summary.get("invoked"):
        llm_final_ok = sum(1 for i in feasible_intents if i.generation_source == "llm_assisted")
        llm_final_rej = [
            {"title": r.title, "reason": r.feasibility_reason}
            for r in rejected_intents
            if r.generation_source == "llm_assisted"
        ]
        llm_summary["passed_final_validation"] = llm_final_ok
        llm_summary["rejected_at_validation"] = len(llm_final_rej)
        llm_summary["rejected_details"] = llm_final_rej

    return all_applicability, feasible_intents, rejected_intents, all_kb_hits, llm_summary
