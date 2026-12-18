from __future__ import annotations

from typing import Literal

from .models import (
    ALL_22_CATEGORIES,
    CategoryApplicability,
    FunctionalityTestContext,
    TestingCategory,
)

AppStatus = Literal["applicable", "conditional", "not_applicable", "unknown"]
AutoSupport = Literal["full", "partial", "unsupported"]
ConfLevel = Literal["high", "medium", "low"]
ExecReady = Literal["ready", "blocked", "requires_exploration"]


def evaluate_applicability_for_context(ctx: FunctionalityTestContext) -> list[CategoryApplicability]:
    """Evaluate all 22 UI testing categories for one functionality across 4 independent dimensions:
    applicability, automation_support, evidence_confidence, and execution_readiness.
    """
    loc = ctx.local
    glob = ctx.global_ctx
    rel = ctx.relational
    c = loc.capabilities
    fn_id = loc.functionality_id
    fn_name = loc.functionality_name
    base_refs = list(loc.route_patterns[:2])

    results: list[CategoryApplicability] = []

    def _add(
        cat: TestingCategory,
        app: AppStatus,
        auto: AutoSupport,
        conf: ConfLevel,
        ready: ExecReady,
        reason: str,
        refs: list[str] | None = None,
    ) -> None:
        results.append(
            CategoryApplicability(
                functionality_id=fn_id,
                functionality_name=fn_name,
                category=cat,
                applicability=app,
                automation_support=auto,
                evidence_confidence=conf,
                execution_readiness=ready,
                evidence_reason=reason,
                evidence_refs=refs if refs is not None else base_refs,
            )
        )

    for cat in ALL_22_CATEGORIES:
        if cat == TestingCategory.UI_ELEMENT:
            if c["has_controls"]:
                _add(cat, "applicable", "full", "high", "ready", f"{len(loc.controls)} interactive control(s) observed.")
            else:
                _add(cat, "not_applicable", "full", "high", "blocked", "No interactive controls observed on this functionality.")

        elif cat == TestingCategory.FUNCTIONAL:
            if c["has_controls"] or loc.observable_outcomes:
                _add(cat, "applicable", "full", "high", "ready", f"Core {loc.functionality_category} behavior with {len(loc.controls)} control(s).")
            else:
                _add(cat, "conditional", "partial", "low", "requires_exploration", "Observed structurally without demonstrated interactions.")

        elif cat == TestingCategory.NAVIGATION:
            if c["has_nav_links"] or rel.cross_route_workflows:
                _add(cat, "applicable", "full", "high", "ready", "Internal navigation links or cross-route transitions observed.")
            else:
                _add(cat, "not_applicable", "full", "medium", "blocked", "No outgoing internal navigation transitions observed.")

        elif cat == TestingCategory.FORM:
            if c["has_forms"]:
                _add(cat, "applicable", "full", "high", "ready", f"{len(loc.forms)} structured form container(s) observed.", [f.form_id for f in loc.forms[:3]])
            elif c["has_inputs"]:
                _add(cat, "conditional", "full", "medium", "ready", "Standalone input controls present outside a formal <form> container.")
            else:
                _add(cat, "not_applicable", "full", "high", "blocked", "No form containers or input fields observed.")

        elif cat == TestingCategory.INPUT_VALIDATION:
            if c["has_inputs"] and c["has_constraints"]:
                _add(cat, "applicable", "full", "high", "ready", f"Inputs with {len(loc.business_rules)} declared/observed validation rule(s).", [r.rule_id for r in loc.business_rules[:3]])
            elif c["has_inputs"]:
                _add(cat, "applicable", "full", "medium", "ready", "User inputs present; boundary/empty/format validation applicable even without declared HTML attributes.")
            else:
                _add(cat, "not_applicable", "full", "high", "blocked", "No user input controls observed.")

        elif cat == TestingCategory.WORKFLOW:
            if rel.cross_route_workflows or any(len(w.step_transition_ids) >= 2 for w in loc.workflows):
                _add(cat, "applicable", "full", "high", "ready", f"{len(loc.workflows)} multi-step workflow(s) observed.", [w.workflow_id for w in loc.workflows[:3]])
            elif c["has_relational_neighbors"]:
                _add(cat, "conditional", "partial", "medium", "requires_exploration", "Connected to neighboring functionalities via shared entities; multi-step sequence inferred.")
            else:
                _add(cat, "not_applicable", "partial", "medium", "blocked", "Single-step isolated interaction with no multi-step workflow evidence.")

        elif cat == TestingCategory.STATE:
            if c["has_multiple_substates"] or c["has_commerce_signals"] or c["has_auth_signals"]:
                _add(cat, "applicable", "full", "high", "ready", f"{len(loc.substate_ids)} behavioral substate(s) or stateful domain transitions observed.", loc.substate_ids[:3])
            else:
                _add(cat, "conditional", "partial", "low", "requires_exploration", "Only 1 substate observed so far; deeper state transitions require targeted interaction.")

        elif cat == TestingCategory.BUSINESS_LOGIC:
            if c["has_constraints"] or c["has_commerce_signals"] or c["has_search_or_sort"]:
                ready: ExecReady = "ready" if (loc.business_rules or c["has_commerce_signals"] or c["has_search_or_sort"]) else "requires_exploration"
                _add(cat, "applicable", "partial", "medium" if loc.business_rules else "low", ready, "Domain/business logic signals present (rules, commerce calculations, or sorting/filtering); oracle relies on explicit rules or metamorphic invariants.")
            else:
                _add(cat, "unknown", "partial", "low", "requires_exploration", "Insufficient specification evidence to confirm domain business rules.")

        elif cat == TestingCategory.DATA_INTEGRITY:
            if c["has_entities"] and (c["has_relational_neighbors"] or c["has_api"]):
                _add(cat, "applicable", "partial", "high", "ready", f"Shared entities ({', '.join(e.name for e in loc.entities[:3])}) enable cross-component or API-UI consistency verification.", [e.entity_id for e in loc.entities[:3]])
            elif c["has_entities"]:
                _add(cat, "conditional", "partial", "medium", "ready", "Local entity data observed; cross-page persistence can be checked via reload/navigation.")
            else:
                _add(cat, "not_applicable", "partial", "medium", "blocked", "No structured data entities observed on this functionality.")

        elif cat == TestingCategory.ERROR_HANDLING:
            if c["has_inputs"] or c["has_api"] or c["has_risks"]:
                _add(cat, "applicable", "full", "high" if (c["has_api"] or c["has_risks"]) else "medium", "ready", "Inputs, API exchanges, or runtime risk indicators support graceful error handling verification.")
            else:
                _add(cat, "conditional", "partial", "low", "ready", "Baseline console/network error monitoring applicable.")

        elif cat == TestingCategory.AUTHENTICATION:
            if c["has_auth_signals"]:
                _add(cat, "applicable", "full", "high", "ready", "Authentication route/form controls observed.")
            else:
                _add(cat, "not_applicable", "full", "high", "blocked", "Functionality is not an authentication surface.")

        elif cat == TestingCategory.AUTHORIZATION:
            if c["requires_auth"] or (glob.has_authentication and loc.functionality_category in ("cart_checkout", "form", "interactive")):
                # Honest separation: applicable/conditional even when multi-role accounts are unavailable!
                _add(cat, "conditional", "partial", "medium", "blocked", "Protected or account-scoped functionality; single-account session cannot verify multi-role RBAC (only anonymous access guard is testable).")
            elif glob.has_authentication:
                _add(cat, "conditional", "partial", "low", "blocked", "Application has authentication, but role-based permission boundaries are unknown.")
            else:
                _add(cat, "not_applicable", "partial", "high", "blocked", "No authentication or protected resource boundary observed.")

        elif cat == TestingCategory.ASYNCHRONOUS:
            if c["has_async_signals"]:
                _add(cat, "applicable", "full", "high" if c["has_api"] else "medium", "ready", f"Observed {len(loc.apis)} XHR/Fetch API(s) or asynchronous UI indicators.")
            else:
                _add(cat, "not_applicable", "full", "medium", "blocked", "No XHR/Fetch APIs or dynamic delay signals observed.")

        elif cat == TestingCategory.VISUAL:
            if c["has_controls"]:
                _add(cat, "applicable", "partial", "medium", "ready", "Bounding-box overlap, clipping, and interception checks supported in Playwright (aesthetic judgment out of scope).")
            else:
                _add(cat, "unknown", "partial", "low", "requires_exploration", "No interactive geometry captured.")

        elif cat == TestingCategory.RESPONSIVE:
            if c["has_controls"]:
                _add(cat, "applicable", "partial", "medium", "ready", "Viewport resize (mobile vs desktop) and horizontal overflow checks supported in Playwright.")
            else:
                _add(cat, "unknown", "partial", "low", "requires_exploration", "No interactive controls to verify across viewports.")

        elif cat == TestingCategory.ACCESSIBILITY:
            if c["has_controls"]:
                _add(cat, "applicable", "partial", "high", "ready", "ARIA labels, accessible names, role semantics, and keyboard focus checks supported (full screen-reader audit partial).")
            else:
                _add(cat, "not_applicable", "partial", "medium", "blocked", "No interactive controls observed.")

        elif cat == TestingCategory.COMPATIBILITY:
            _add(cat, "applicable", "unsupported", "low", "blocked", "Cross-browser/device compatibility requires multi-engine matrix outside single-Chromium prototype.")

        elif cat == TestingCategory.USABILITY:
            _add(cat, "conditional", "unsupported", "low", "blocked", "Subjective task ease and UX clarity require human evaluation rather than automated pass/fail oracles.")

        elif cat == TestingCategory.PERFORMANCE:
            if c["has_controls"] or c["has_api"]:
                _add(cat, "applicable", "partial", "medium", "ready", "Basic client interaction latency and navigation timing measurable (load/stress testing out of scope).")
            else:
                _add(cat, "conditional", "partial", "low", "requires_exploration", "Minimal interaction timing baseline.")

        elif cat == TestingCategory.RECOVERY:
            if c["has_multiple_substates"] or c["has_commerce_signals"] or c["has_forms"] or c["requires_auth"]:
                _add(cat, "applicable", "partial", "medium", "ready", "Stateful/authenticated/form functionality supports page-reload and session-persistence recovery checks.")
            else:
                _add(cat, "not_applicable", "partial", "medium", "blocked", "Stateless view with no persistent session or user data state observed.")

        elif cat == TestingCategory.SECURITY:
            if c["has_inputs"] or c["has_auth_signals"] or c["has_api"]:
                _add(cat, "applicable", "partial", "medium", "ready", "Client-side escaping (harmless reflected payload), auth-rejection, and error-leakage checks supported (full pentest out of scope).")
            else:
                _add(cat, "conditional", "partial", "low", "requires_exploration", "No user inputs or API endpoints observed on this functionality.")

        elif cat == TestingCategory.LOCALIZATION:
            if c["has_locale_signals"] or glob.has_locale_controls:
                _add(cat, "applicable", "partial", "medium" if c["has_locale_signals"] else "low", "ready" if c["has_locale_signals"] else "requires_exploration", "Language/locale controls or i18n signals detected in application.")
            else:
                _add(cat, "unknown", "partial", "low", "requires_exploration", "No language/locale switcher or multi-locale evidence observed.")

    return results
