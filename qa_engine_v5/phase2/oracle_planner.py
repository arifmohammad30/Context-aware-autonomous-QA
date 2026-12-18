from __future__ import annotations

import re

from ..models import ApplicationModelV5, ControlNode, MutationRisk
from .models import (
    FunctionalityTestContext,
    OracleLevel,
    OracleSpecV5,
    TestIntentV5,
    TestStepV5,
    TestingCategory,
)

_ACTIVE_SECURITY_RE = re.compile(r"\b(bola|bfla|idor|csrf|sql\s*injection|privilege\s*escalation)\b", re.I)


def baseline_technical_oracles(refs: list[str] | None = None) -> list[OracleSpecV5]:
    return [
        OracleSpecV5(
            oracle_level=OracleLevel.TECHNICAL_HEALTH,
            description="No uncaught console or page runtime errors occur during execution.",
            check_kind="no_new_console_errors",
            expected_signal="0 new uncaught console/page errors",
            non_circular=True,
            confidence=0.95,
            evidence_refs=refs or [],
        ),
        OracleSpecV5(
            oracle_level=OracleLevel.TECHNICAL_HEALTH,
            description="No HTTP 5xx server errors occur on application endpoints.",
            check_kind="no_5xx_network_errors",
            expected_signal="0 HTTP 5xx responses",
            non_circular=True,
            confidence=0.95,
            evidence_refs=refs or [],
        ),
    ]


def validate_feasibility_and_oracles(
    intent: TestIntentV5,
    ctx: FunctionalityTestContext,
    controls_by_id: dict[str, ControlNode],
    model: ApplicationModelV5 | None = None,
    allow_destructive: bool = False,
    allow_active_security: bool = False,
    has_credentials: bool = False,
) -> TestIntentV5:
    """Pre-Execution Feasibility, Prerequisite Reachability, Oracle Suitability & Authorization Gatekeeper.
    Never claims empirical executability before Phase 3; classifies pre_execution_readiness honestly.
    """
    static_reasons: list[str] = []
    oracle_issues: list[str] = []

    if not intent.steps:
        intent.static_feasible = False
        intent.feasible = False
        intent.pre_execution_readiness = "unobservable"
        intent.feasibility_reason = "no_executable_steps"
        intent.execution_status = "blocked"
        return intent

    needs_overlay_dismiss = False
    for step in intent.steps:
        if step.control_id:
            ctrl = controls_by_id.get(step.control_id)
            if ctrl is None:
                static_reasons.append(f"ungrounded_control_id:{step.control_id}")
                continue
            if not ctrl.locators and not step.locators:
                static_reasons.append(f"missing_locators:{ctrl.control_id}")
            elif not step.locators:
                step.locators = list(ctrl.locators)
            if step.action == "fill" and step.input_value is None:
                step.input_value = "QA sample input"
            if ctrl.mutation_risk == MutationRisk.DESTRUCTIVE and not allow_destructive:
                static_reasons.append(f"destructive_action_blocked:{ctrl.label}")
            if not ctrl.authorized and ctrl.block_reason == "external_origin":
                static_reasons.append(f"external_origin_blocked:{ctrl.label}")
            if ctrl.obstructed_by_modal or ctrl.readiness_status == "obstructed":
                needs_overlay_dismiss = True

    if needs_overlay_dismiss and "dismiss_blocking_overlay" not in intent.preconditions:
        intent.preconditions.insert(0, "dismiss_blocking_overlay")
        if not any(s.action == "dismiss_overlay" for s in intent.steps):
            intent.steps.insert(
                0,
                TestStepV5(
                    step_index=0,
                    action="dismiss_overlay",
                    target_route=intent.target_route,
                    note="Dismiss active blocking modal/drawer before interacting with background control",
                ),
            )
            for idx, st in enumerate(intent.steps, start=1):
                st.step_index = idx

    # 1. Prerequisite reachability: considers auth_scope, available auth workflow, AND credential availability
    if "authenticated_session" in intent.preconditions:
        has_auth_wf = bool(
            model is not None and any(
                f.category == "authentication" or any("login" in r.lower() or "signin" in r.lower() for r in f.route_patterns)
                for f in model.functionalities
            )
        )
        if ctx.global_ctx.auth_scope == "authenticated_verified":
            intent.prerequisite_reachability = "satisfied"
        elif has_auth_wf and has_credentials:
            intent.prerequisite_reachability = "reachable_via_workflow"
        elif has_auth_wf:
            intent.prerequisite_reachability = "requires_credentials"
        else:
            intent.prerequisite_reachability = "unreachable"
    else:
        intent.prerequisite_reachability = "satisfied"

    # 2. Oracle suitability & observation capability check
    distinct_related = [r for r in intent.related_routes if r and r != intent.target_route]
    for o in intent.oracles:
        if o.oracle_level == OracleLevel.API_UI_CONSISTENCY and not ctx.local.capabilities.get("has_api", False):
            oracle_issues.append("api_ui_oracle_requires_observed_api")
        if o.oracle_level == OracleLevel.CROSS_COMPONENT_CONSISTENCY and not distinct_related:
            oracle_issues.append("cross_component_oracle_requires_distinct_related_route")

    if oracle_issues:
        intent.oracle_suitable = False
        intent.oracle_suitability_reason = "; ".join(oracle_issues)
    else:
        intent.oracle_suitable = True
        intent.oracle_suitability_reason = "suitable"

    # 3. Intent-level security authorization classification
    sec_blob = f"{intent.title} {intent.technique} {' '.join(intent.kb_references)}"
    if intent.testing_category in (TestingCategory.SECURITY, TestingCategory.AUTHORIZATION):
        if _ACTIVE_SECURITY_RE.search(sec_blob):
            intent.security_authorization = "requires_explicit_authorization"
        else:
            intent.security_authorization = "benign_safe_probe"
    else:
        intent.security_authorization = "not_security"

    # 4. Technical health baseline + non-circularity discipline
    existing_kinds = {o.check_kind for o in intent.oracles}
    for base_o in baseline_technical_oracles(intent.evidence_refs[:2]):
        if base_o.check_kind not in existing_kinds:
            intent.oracles.append(base_o)

    has_behavioral_oracle = any(
        o.oracle_level != OracleLevel.TECHNICAL_HEALTH and o.non_circular
        for o in intent.oracles
    )
    intent.verification_mode = "assertive" if (has_behavioral_oracle and intent.oracle_suitable) else "exploratory_only"

    # 5. Pre-execution readiness (honest static classification prior to Phase 3 live execution)
    intent.static_feasible = len(static_reasons) == 0
    if not intent.static_feasible:
        intent.feasible = False
        intent.pre_execution_readiness = "blocked_by_policy"
        intent.feasibility_reason = "; ".join(static_reasons)
        intent.execution_status = "blocked"
    elif not intent.oracle_suitable:
        intent.feasible = False
        intent.pre_execution_readiness = "unobservable"
        intent.feasibility_reason = f"unsuitable_oracle:{intent.oracle_suitability_reason}"
        intent.execution_status = "blocked"
    elif intent.security_authorization == "requires_explicit_authorization" and not allow_active_security:
        intent.feasible = False
        intent.pre_execution_readiness = "blocked_by_policy"
        intent.feasibility_reason = "active_security_requires_explicit_authorization"
        intent.execution_status = "blocked"
    elif intent.prerequisite_reachability == "unreachable":
        intent.feasible = False
        intent.pre_execution_readiness = "blocked_by_policy"
        intent.feasibility_reason = "prerequisite_unreachable:authenticated_session"
        intent.execution_status = "blocked"
    elif intent.prerequisite_reachability == "requires_credentials":
        intent.feasible = True
        intent.pre_execution_readiness = "requires_credentials"
        intent.feasibility_reason = "statically_feasible_requires_credentials_for_auth_workflow"
    elif intent.prerequisite_reachability == "reachable_via_workflow":
        intent.feasible = True
        intent.pre_execution_readiness = "requires_prerequisite_workflow"
        intent.feasibility_reason = "statically_feasible_via_prerequisite_workflow"
    else:
        intent.feasible = True
        intent.pre_execution_readiness = "ready_for_execution"
        intent.feasibility_reason = "grounded_and_statically_feasible"
    return intent
