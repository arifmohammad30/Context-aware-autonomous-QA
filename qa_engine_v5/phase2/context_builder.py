from __future__ import annotations

import re
from collections import defaultdict

from ..models import ActionType, ApiExchange, ApplicationModelV5, BusinessRule, ControlNode, DomainEntity, Functionality
from .models import (
    FunctionalityBehaviorProfile,
    FunctionalityTestContext,
    GlobalAppContext,
    LocalFunctionalityContext,
    RelationalContext,
    RelationalNeighbor,
)

_LOCALE_RE = re.compile(r"\b(language|locale|lang|english|deutsch|español|français|currency|translate|i18n)\b", re.I)
_AUTH_RE = re.compile(r"\b(login|log\s*in|sign\s*in|signin|register|sign\s*up|signup|password|auth|account)\b", re.I)
_COMMERCE_RE = re.compile(r"\b(cart|basket|checkout|order|product|price|catalog|shop|inventory|buy|add to)\b", re.I)
_SEARCH_SORT_RE = re.compile(r"\b(search|filter|sort|query|find|order by|category|brand)\b", re.I)
_ASYNC_RE = re.compile(r"\b(ajax|delay|async|wait|loading|spinner|fetch|autocomplete|live)\b", re.I)
_DIALOG_RE = re.compile(r"\b(alert|confirm|prompt|dialog|modal)\b", re.I)
_PAGINATION_TABLE_RE = re.compile(r"\b(next|previous|page|pagination|table|rows|sort)\b", re.I)
_CART_VIEW_RE = re.compile(r"/(cart|view_cart|basket|checkout)", re.I)
_DETAIL_VIEW_RE = re.compile(r"/(product_details|inventory-item|prod\.html|catalogue/\{slug\}_\{id\}|reservation/)", re.I)


def build_global_context(model: ApplicationModelV5) -> GlobalAppContext:
    shared_rules = [r for r in model.business_rules if r.scope in ("shared_component", "app_wide")]
    all_labels = " ".join(c.label for c in model.controls[:200])
    all_routes = " ".join(t.route_pattern for t in model.templates)
    has_auth = bool(
        model.auth_scope != "anonymous"
        or any(f.category == "authentication" for f in model.functionalities)
        or _AUTH_RE.search(all_routes)
    )
    has_commerce = bool(
        model.domain == "e_commerce"
        or any(f.category in ("catalog", "cart_checkout") for f in model.functionalities)
        or _COMMERCE_RE.search(all_routes)
    )
    has_locale = bool(
        _LOCALE_RE.search(all_labels)
        or any(e.name.lower() == "language" for e in model.entities)
    )
    return GlobalAppContext(
        run_id=model.run_id,
        target_url=model.target_url,
        architecture=model.architecture,
        domain=model.domain,
        auth_scope=model.auth_scope,
        summary=model.summary,
        total_routes_discovered=model.coverage.routes_discovered,
        total_routes_visited=model.coverage.routes_visited,
        has_backend_apis=bool(model.api_endpoints),
        has_authentication=has_auth,
        has_commerce_flow=has_commerce,
        has_locale_controls=has_locale,
        shared_component_rules=shared_rules,
        global_nfrs=list(model.non_functional_observations),
        unvisited_routes=list(model.unvisited_routes),
    )


def _compute_capabilities(
    fn: Functionality,
    ctrls: list[ControlNode],
    forms_count: int,
    rules: list[BusinessRule],
    apis: list[ApiExchange],
    entities: list[DomainEntity],
    workflows_count: int,
    risks_count: int,
    neighbors: list[RelationalNeighbor],
) -> dict[str, bool]:
    blob = f"{fn.name} {fn.category} {fn.description} {' '.join(fn.route_patterns)} {' '.join(c.label for c in ctrls)}".lower()
    auth_ctrls = [c for c in ctrls if c.authorized]
    inputs = [c for c in auth_ctrls if c.action_type in (ActionType.FILL, ActionType.SELECT, ActionType.CHECK, ActionType.UPLOAD)]
    pw_inputs = [c for c in inputs if c.input_type == "password" or "password" in c.label.lower()]
    email_inputs = [c for c in inputs if c.input_type == "email" or "email" in c.label.lower()]
    file_inputs = [c for c in inputs if c.action_type == ActionType.UPLOAD or c.input_type == "file"]
    standalone_inputs = [c for c in inputs if c.action_type == ActionType.FILL and c.form_id is None]
    numeric_inputs = [
        c for c in inputs
        if (c.input_type in ("number", "range") or any(k in c.constraints for k in ("min", "max")) or any(k in c.label.lower() for k in ("qty", "quantity", "amount", "price", "count")))
    ]
    constrained_inputs = [c for c in inputs if c.required or bool(c.constraints)]
    nav_links = [c for c in auth_ctrls if c.href is not None]
    obstructed = [c for c in ctrls if c.readiness_status in ("obstructed", "intercepted", "disabled", "offscreen")]
    has_real_auth_surface = bool(pw_inputs) or (
        fn.category == "authentication" and any(k in " ".join(fn.route_patterns).lower() for k in ("login", "signin", "signup", "register", "auth"))
    )
    has_object_id_ep = any("{id}" in ex.endpoint_pattern for ex in apis)
    has_dialog = bool(_DIALOG_RE.search(blob)) and any(c.action_type == ActionType.CLICK for c in auth_ctrls)
    has_pag_or_tbl = fn.category == "pagination" or bool(_PAGINATION_TABLE_RE.search(" ".join(c.label for c in auth_ctrls)))
    fn_route_set = set(fn.route_patterns)
    has_distinct_cart_view = any(
        any(_CART_VIEW_RE.search(rp) and rp not in fn_route_set for rp in nb.route_patterns)
        for nb in neighbors
    )
    has_detail_neighbor = any(
        any(_DETAIL_VIEW_RE.search(rp) and rp not in fn_route_set for rp in nb.route_patterns)
        for nb in neighbors
    )
    return {
        "has_controls": bool(auth_ctrls),
        "has_inputs": bool(inputs),
        "has_standalone_input": bool(standalone_inputs),
        "has_email_input": bool(email_inputs),
        "has_numeric_input": bool(numeric_inputs),
        "has_file_input": bool(file_inputs),
        "has_constraints": bool(constrained_inputs or len(rules) > 0),
        "has_forms": forms_count > 0,
        "has_nav_links": bool(nav_links) or len(fn.route_patterns) > 1,
        "has_api": len(apis) > 0,
        "has_object_id_endpoint": has_object_id_ep,
        "has_async_signals": len(apis) > 0 or bool(_ASYNC_RE.search(blob)),
        "has_multiple_substates": len(fn.substate_ids) > 1,
        "has_workflows": workflows_count > 0,
        "has_entities": len(entities) > 0,
        "has_auth_signals": has_real_auth_surface,
        "has_commerce_signals": fn.category in ("catalog", "cart_checkout", "sorting") or bool(_COMMERCE_RE.search(blob)),
        "has_distinct_cart_view": has_distinct_cart_view,
        "has_detail_neighbor": has_detail_neighbor,
        "has_search_or_sort": fn.category in ("search_filter", "sorting") or bool(_SEARCH_SORT_RE.search(blob)),
        "has_table_or_pagination": has_pag_or_tbl,
        "has_dialog_trigger": has_dialog,
        "has_locale_signals": bool(_LOCALE_RE.search(blob)),
        "has_obstructed_or_tricky_controls": bool(obstructed),
        "has_risks": risks_count > 0,
        "has_relational_neighbors": len(neighbors) > 0,
        "requires_auth": "authenticated_session" in fn.preconditions,
    }


def _build_behavior_profile(
    fn: Functionality,
    ctrls: list[ControlNode],
    rules: list[BusinessRule],
    entities: list[DomainEntity],
    apis: list[ApiExchange],
    neighbors: list[RelationalNeighbor],
    caps: dict[str, bool],
) -> FunctionalityBehaviorProfile:
    """Explicit functionality-level behavioral understanding grounded in Phase 1 observations."""
    auth_ctrls = [c for c in ctrls if c.authorized]
    p_inputs = [f"{c.label} ({c.input_type or c.action_type.value})" for c in auth_ctrls if c.action_type in (ActionType.FILL, ActionType.SELECT, ActionType.CHECK, ActionType.UPLOAD)][:8]
    p_actions = [f"{c.action_type.value} '{c.label}'" for c in auth_ctrls if c.action_type in (ActionType.CLICK, ActionType.SUBMIT)][:8]
    aff_ents = [e.name for e in entities]

    transformations: list[str] = []
    invariants: list[str] = []
    unknowns: list[str] = []

    if caps["has_auth_signals"]:
        transformations.append("Valid credentials establish authenticated session; invalid/empty credentials remain unauthenticated.")
        invariants.append("Invalid or empty credentials never grant authenticated session state.")
    if caps["has_constraints"]:
        transformations.append(f"Inputs enforce {len(rules)} observed constraint/validation rule(s).")
        invariants.append("Out-of-bounds or missing required inputs are rejected or clamped.")
    if caps["has_distinct_cart_view"]:
        transformations.append("Adding an item updates cart state reflected on the dedicated cart/basket view.")
        invariants.append("Item identity and unit price remain consistent between catalog/detail and cart views.")
    if caps["has_detail_neighbor"]:
        transformations.append("Selecting an item navigates to its detail view.")
        invariants.append("Item title and displayed price match between listing and detail view.")
    if caps["has_search_or_sort"]:
        transformations.append("Search/filter narrows visible items; sorting reorders items without dropping entries.")
        invariants.append("Sorting preserves item count and follows selected ordering direction.")
    if caps["has_standalone_input"] and not caps["has_forms"]:
        transformations.append("Submitting standalone input updates visible view state or active filter/list.")
        unknowns.append("Exact intended persistence or acceptance specification for standalone input is not declared in HTML.")
    if not rules and caps["has_inputs"]:
        unknowns.append("No explicit server-side or HTML validation specification observed for input acceptance rules.")
    if not apis:
        unknowns.append("No backend JSON API observed (verification limited to client-side DOM/state observables).")

    return FunctionalityBehaviorProfile(
        purpose=fn.description,
        primary_inputs=p_inputs,
        primary_actions=p_actions,
        affected_entities=aff_ents,
        expected_transformations=transformations,
        candidate_invariants=invariants,
        prerequisites=list(fn.preconditions),
        observable_outcomes=list(fn.observable_outcomes),
        evidence_refs=list(fn.evidence_refs[:6]),
        unknowns=unknowns,
    )


def build_functionality_contexts(model: ApplicationModelV5) -> tuple[GlobalAppContext, list[FunctionalityTestContext]]:
    """Build 3-level (Global + Local + Relational) contexts + BehaviorProfile for all Phase 1 functionalities."""
    global_ctx = build_global_context(model)

    controls_by_id = {c.control_id: c for c in model.controls}
    substates_by_id = {s.substate_id: s for s in model.substates}
    forms_by_id = {f.form_id: f for f in model.forms}
    entities_by_name = {e.name: e for e in model.entities}
    apis_by_ep: dict[str, list[ApiExchange]] = defaultdict(list)
    for ex in model.api_endpoints:
        apis_by_ep[ex.endpoint_pattern].append(ex)

    funcs_by_entity: dict[str, list[Functionality]] = defaultdict(list)
    funcs_by_route: dict[str, list[Functionality]] = defaultdict(list)
    for fn in model.functionalities:
        for ename in fn.entity_names:
            funcs_by_entity[ename].append(fn)
        for rp in fn.route_patterns:
            funcs_by_route[rp].append(fn)

    contexts: list[FunctionalityTestContext] = []

    for fn in model.functionalities:
        fn_routes = set(fn.route_patterns)

        # 1. Local controls: start with authorized direct controls AND always merge actionable non-footer substate inputs/filters
        #    (fixes TodoMVC where <input placeholder="What needs to be done?"> sits inside <header>!)
        local_ctrls: list[ControlNode] = []
        seen_cids: set[str] = set()
        for cid in fn.control_ids:
            c = controls_by_id.get(cid)
            if c and c.authorized and cid not in seen_cids:
                seen_cids.add(cid)
                local_ctrls.append(c)

        for sid in fn.substate_ids:
            sub = substates_by_id.get(sid)
            if not sub:
                continue
            for cid in sub.control_ids:
                if cid in seen_cids:
                    continue
                c = controls_by_id.get(cid)
                if not c or not c.authorized:
                    continue
                # Always include actionable inputs (even in <header> like TodoMVC/search bars) and main/form/tab/dialog controls
                is_input = c.action_type in (ActionType.FILL, ActionType.SELECT, ActionType.CHECK, ActionType.UPLOAD)
                is_functional_region = c.region in ("main", "form", "dialog", "drawer")
                is_filter_or_tab = c.role in ("tab", "menuitem") or c.label.lower() in ("all", "active", "completed", "clear completed", "next", "previous")
                if (is_input and c.region != "footer") or is_functional_region or is_filter_or_tab or not local_ctrls:
                    seen_cids.add(cid)
                    local_ctrls.append(c)

        # 2. Local forms, rules, entities, APIs, workflows, risks, and Phase 2 opportunities
        local_form_ids = {c.form_id for c in local_ctrls if c.form_id}
        for sid in fn.substate_ids:
            sub = substates_by_id.get(sid)
            if sub:
                local_form_ids.update(sub.form_ids)
        local_forms = [forms_by_id[fid] for fid in local_form_ids if fid in forms_by_id]

        local_rules = [
            r for r in model.business_rules
            if r.route_pattern in fn_routes or r.functionality_name == fn.name
        ]
        local_entities = [entities_by_name[en] for en in fn.entity_names if en in entities_by_name]
        local_apis = [ex for ep in fn.api_endpoints for ex in apis_by_ep.get(ep, [])]
        local_workflows = [w for w in model.workflows if any(r in fn_routes for r in w.route_sequence)]
        local_risks = [rk for rk in model.risk_indicators if rk.route_pattern in fn_routes or rk.route_pattern == "*"]
        local_opps = [
            opp for opp in model.phase2_readiness.phase2_testing_opportunities
            if any(rp in opp for rp in fn_routes)
        ]

        # 3. Relational context: shared entities, EntityRelationships, multi-route workflows, and outgoing route links
        neighbors_by_id: dict[str, RelationalNeighbor] = {}
        local_ent_set = set(fn.entity_names)

        for ename in fn.entity_names:
            for other in funcs_by_entity.get(ename, []):
                if other.functionality_id == fn.functionality_id:
                    continue
                nb = neighbors_by_id.get(other.functionality_id)
                if nb is None:
                    neighbors_by_id[other.functionality_id] = RelationalNeighbor(
                        functionality_id=other.functionality_id,
                        functionality_name=other.name,
                        category=other.category,
                        route_patterns=list(other.route_patterns),
                        connection_reason=f"shared_entity:{ename}",
                        shared_entities=[ename],
                    )
                elif ename not in nb.shared_entities:
                    nb.shared_entities.append(ename)

        rel_edges = [
            rel for rel in model.entity_relationships
            if rel.source_entity in local_ent_set or rel.target_entity in local_ent_set
        ]
        for rel in rel_edges:
            partner_ent = rel.target_entity if rel.source_entity in local_ent_set else rel.source_entity
            for other in funcs_by_entity.get(partner_ent, []):
                if other.functionality_id == fn.functionality_id or other.functionality_id in neighbors_by_id:
                    continue
                neighbors_by_id[other.functionality_id] = RelationalNeighbor(
                    functionality_id=other.functionality_id,
                    functionality_name=other.name,
                    category=other.category,
                    route_patterns=list(other.route_patterns),
                    connection_reason=f"entity_rel:{rel.source_entity}-{rel.relation_type}->{rel.target_entity}",
                    shared_entities=[partner_ent],
                )

        cross_wfs = [w for w in local_workflows if len(w.route_sequence) > 1]
        for wf in cross_wfs:
            for rp in wf.route_sequence:
                if rp in fn_routes:
                    continue
                for other in funcs_by_route.get(rp, []):
                    if other.functionality_id == fn.functionality_id or other.functionality_id in neighbors_by_id:
                        continue
                    neighbors_by_id[other.functionality_id] = RelationalNeighbor(
                        functionality_id=other.functionality_id,
                        functionality_name=other.name,
                        category=other.category,
                        route_patterns=list(other.route_patterns),
                        connection_reason=f"workflow:{wf.workflow_id}",
                        shared_entities=[],
                    )

        # Reconcile preconditions against actual Phase 1 auth_scope:
        # If the entire Phase 1 crawl was anonymous and reached this route without 401/403,
        # a DOM 'Log out' text heuristic (e.g., hidden navbar link) does NOT make the route auth-gated!
        raw_preconds = list(fn.preconditions)
        auth_contradicted = False
        if model.auth_scope == "anonymous" and "authenticated_session" in raw_preconds:
            has_auth_wall = any(
                b.kind == "auth_wall" and b.route_pattern in fn_routes
                for b in model.coverage_boundaries
            )
            if not has_auth_wall:
                raw_preconds = [p for p in raw_preconds if p != "authenticated_session"]
                auth_contradicted = True

        upstream_preconds = list(dict.fromkeys(
            raw_preconds + [
                p for w in cross_wfs for p in w.preconditions
                if not (model.auth_scope == "anonymous" and p == "authenticated_session")
            ]
        ))
        neighbor_list = list(neighbors_by_id.values())[:10]

        caps = _compute_capabilities(
            fn=fn,
            ctrls=local_ctrls,
            forms_count=len(local_forms),
            rules=local_rules,
            apis=local_apis,
            entities=local_entities,
            workflows_count=len(local_workflows),
            risks_count=len(local_risks),
            neighbors=neighbor_list,
        )
        caps["requires_auth"] = "authenticated_session" in raw_preconds
        b_profile = _build_behavior_profile(
            fn=fn,
            ctrls=local_ctrls,
            rules=local_rules,
            entities=local_entities,
            apis=local_apis,
            neighbors=neighbor_list,
            caps=caps,
        )
        b_profile.prerequisites = list(raw_preconds)
        if auth_contradicted:
            b_profile.unknowns.append(
                "Phase 1 detected a logout label in DOM during an anonymous session; route was reached publicly so authenticated_session is not treated as a hard blocker."
            )

        local_ctx = LocalFunctionalityContext(
            functionality_id=fn.functionality_id,
            functionality_name=fn.name,
            functionality_category=fn.category,
            description=fn.description,
            status=fn.status,
            route_patterns=list(fn.route_patterns),
            substate_ids=list(fn.substate_ids),
            controls=local_ctrls,
            forms=local_forms,
            business_rules=local_rules,
            entities=local_entities,
            apis=local_apis,
            workflows=local_workflows,
            risks=local_risks,
            preconditions=raw_preconds,
            observable_outcomes=list(fn.observable_outcomes),
            phase2_opportunities=local_opps,
            behavior_profile=b_profile,
            capabilities=caps,
        )
        rel_ctx = RelationalContext(
            connected_functionalities=neighbor_list,
            entity_relationships=rel_edges,
            cross_route_workflows=cross_wfs,
            upstream_preconditions=upstream_preconds,
        )
        contexts.append(FunctionalityTestContext(global_ctx=global_ctx, local=local_ctx, relational=rel_ctx))

    return global_ctx, contexts
