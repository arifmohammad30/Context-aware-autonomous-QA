from __future__ import annotations

import re
from collections import defaultdict
from typing import Any, Literal

from .llm import HybridLLMClient
from .models import (
    ActionType,
    ApiExchange,
    ApplicationModelV5,
    BehavioralSubState,
    BusinessRule,
    CausalTransition,
    ControlNode,
    CoverageBoundary,
    CoverageMetrics,
    DomainEntity,
    EntityRelationship,
    EvidenceSource,
    ExplorationConfig,
    FormContainer,
    Functionality,
    FunctionalityReadiness,
    KnowledgeCategoryAudit,
    NonFunctionalObservation,
    PageTemplate,
    Phase2ReadinessReport,
    RiskIndicator,
    TimingBreakdown,
    Workflow,
    utc_now,
)

_API_PREFIX_NOISE = {"api", "rest", "v1", "v2", "v3", "public", "internal", "status", "search"}
_INFRA_ENDPOINT_RE = re.compile(
    r"(/socket\.io|/assets/|/i18n/|\.json(\?|$)|/cdn-cgi/|/application-version|/application-configuration|/pagead/)",
    re.I,
)
_METHOD_TO_OP = {"GET": "read", "POST": "create", "PUT": "update", "PATCH": "update", "DELETE": "delete"}
_SEARCH_RE = re.compile(r"\b(search|filter|query|find|category|brand)\b", re.I)
_SORT_RE = re.compile(r"\b(sort|order by|price.*low|price.*high|name.*a to z)\b", re.I)
_CART_RE = re.compile(r"\b(add to cart|add to basket|cart|basket|checkout|remove)\b", re.I)
_AUTH_RE = re.compile(r"\b(login|log in|sign in|signin|register|sign up|signup|password|forgot)\b", re.I)
_PAGINATION_RE = re.compile(r"\b(next page|previous page|pagination|page \d+)\b", re.I)
_NEWSLETTER_RE = re.compile(r"\b(subscrib|newsletter)\b", re.I)


def _singularize_pascal(token: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", " ", token).strip()
    if not clean:
        return "Resource"
    words = clean.split()
    last = words[-1]
    if len(last) > 3 and last.lower().endswith("ies"):
        last = last[:-3] + "y"
    elif len(last) > 3 and last.lower().endswith("s") and not last.lower().endswith("ss"):
        last = last[:-1]
    words[-1] = last
    return "".join(w.capitalize() for w in words)


def _entity_name_from_endpoint(endpoint_pattern: str) -> str | None:
    if _INFRA_ENDPOINT_RE.search(endpoint_pattern):
        return None
    path = endpoint_pattern.split("?")[0]
    segs = [s for s in path.split("/") if s and s != "{id}" and s.lower() not in _API_PREFIX_NOISE]
    if not segs:
        return None
    return _singularize_pascal(segs[-1])


def _extract_entities_and_relationships(
    exchanges: list[ApiExchange],
    templates: list[PageTemplate],
    forms: list[FormContainer],
    controls_by_id: dict[str, ControlNode],
) -> tuple[list[DomainEntity], list[EntityRelationship]]:
    """Multi-source entity extraction: API schemas + repeated DOM cards + tables + structured forms."""
    by_name: dict[str, DomainEntity] = {}

    # 1. API request/response schemas
    for ex in exchanges:
        if ex.status_code >= 500 or _INFRA_ENDPOINT_RE.search(ex.endpoint_pattern):
            continue
        ename = _entity_name_from_endpoint(ex.endpoint_pattern)
        if not ename:
            continue
        attrs = dict(ex.request_schema)
        attrs.update(ex.response_schema)
        if not attrs and ex.status_code >= 400:
            continue
        op = "list" if (ex.method == "GET" and ex.response_root_kind == "array") else _METHOD_TO_OP.get(ex.method, "read")
        ent = by_name.get(ename)
        if ent is None:
            by_name[ename] = DomainEntity(
                name=ename,
                attributes=attrs,
                source_endpoints=[ex.endpoint_pattern],
                operations=[op],
                evidence_source=EvidenceSource.API_SCHEMA,
                evidence_refs=[ex.exchange_id],
                knowledge_status="observed",
                confidence=0.92 if attrs else 0.78,
            )
        else:
            ent.attributes.update(attrs)
            if ex.endpoint_pattern not in ent.source_endpoints:
                ent.source_endpoints.append(ex.endpoint_pattern)
            if op not in ent.operations:
                ent.operations.append(op)
            if ex.exchange_id not in ent.evidence_refs and len(ent.evidence_refs) < 8:
                ent.evidence_refs.append(ex.exchange_id)

    # 2. Repeated DOM cards (e.g., Product cards on SauceDemo / AutomationExercise / Juice Shop)
    for tpl in templates:
        for cs in tpl.card_schemas:
            attrs = dict(cs.get("attributes") or {})
            actions = [str(a).lower() for a in (cs.get("action_labels") or [])]
            has_price = "price" in attrs
            has_cart = any("cart" in a or "basket" in a for a in actions)
            ename = "Product" if (has_price or has_cart or any(k in tpl.route_pattern.lower() for k in ("product", "inventory", "shop", "catalog"))) else "CatalogItem"
            ops = ["list", "read"]
            if has_cart:
                ops.append("add_to_cart")
            ent = by_name.get(ename)
            if ent is None:
                by_name[ename] = DomainEntity(
                    name=ename,
                    attributes=attrs,
                    source_routes=[tpl.route_pattern],
                    operations=ops,
                    evidence_source=EvidenceSource.DOM_STRUCTURE,
                    evidence_refs=[tpl.template_id],
                    knowledge_status="observed",
                    confidence=0.86,
                )
            else:
                for k, v in attrs.items():
                    ent.attributes.setdefault(k, v)
                if tpl.route_pattern not in ent.source_routes:
                    ent.source_routes.append(tpl.route_pattern)
                for op in ops:
                    if op not in ent.operations:
                        ent.operations.append(op)
                if tpl.template_id not in ent.evidence_refs and len(ent.evidence_refs) < 8:
                    ent.evidence_refs.append(tpl.template_id)

        # 3. Structured HTML tables
        for ts in tpl.table_schemas:
            cols = ts.get("columns") or []
            if len(cols) < 2:
                continue
            ename = _singularize_pascal(tpl.primary_heading or tpl.route_pattern.strip("/") or "TableRecord")
            if ename in ("Home", "Index", "SwagLabs", "Automationexercise"):
                ename = "CartItem" if "cart" in tpl.route_pattern.lower() else "TableRecord"
            attrs = {c.lower().replace(" ", "_"): "string" for c in cols[:10]}
            ent = by_name.get(ename)
            if ent is None:
                by_name[ename] = DomainEntity(
                    name=ename,
                    attributes=attrs,
                    source_routes=[tpl.route_pattern],
                    operations=["list"],
                    evidence_source=EvidenceSource.DOM_STRUCTURE,
                    evidence_refs=[tpl.template_id],
                    knowledge_status="observed",
                    confidence=0.82,
                )

    # 4. Structured <form> containers (always complement API/cards for DOM-driven apps!)
    seen_form_sigs: set[str] = set()
    for fm in forms:
        if not fm.input_control_ids:
            continue
        if fm.region in ("footer", "header", "nav"):
            if fm.component_signature in seen_form_sigs:
                continue
            seen_form_sigs.add(fm.component_signature)
        attrs: dict[str, str] = {}
        labels_blob = " ".join((controls_by_id[cid].label for cid in fm.input_control_ids if cid in controls_by_id)).lower()
        for cid in fm.input_control_ids:
            c = controls_by_id.get(cid)
            if c:
                attrs[c.label] = c.input_type or c.tag
        if not attrs:
            continue
        if _AUTH_RE.search(fm.title + " " + fm.route_pattern + " " + labels_blob):
            ename = "UserCredentials"
        elif _NEWSLETTER_RE.search(fm.title + " " + labels_blob) or fm.region == "footer":
            ename = "NewsletterSubscription"
        elif any(k in (fm.route_pattern + " " + labels_blob).lower() for k in ("checkout", "postal", "zip", "shipping")):
            ename = "CheckoutOrder"
        elif any(k in (fm.route_pattern + " " + fm.title).lower() for k in ("contact", "feedback", "review")):
            ename = "CustomerFeedback"
        else:
            raw_name = fm.title if not fm.title.lower().startswith("form ") else (fm.route_pattern.strip("/").split("/")[-1] or "FormSubmission")
            ename = _singularize_pascal(raw_name)

        ent = by_name.get(ename)
        if ent is None:
            by_name[ename] = DomainEntity(
                name=ename,
                attributes=attrs,
                source_routes=[fm.route_pattern],
                operations=["submit"],
                evidence_source=EvidenceSource.DOM_CONSTRAINT,
                evidence_refs=[fm.form_id],
                knowledge_status="observed",
                confidence=0.80,
            )
        else:
            for k, v in attrs.items():
                ent.attributes.setdefault(k, v)
            if fm.route_pattern not in ent.source_routes:
                ent.source_routes.append(fm.route_pattern)
            if fm.form_id not in ent.evidence_refs and len(ent.evidence_refs) < 8:
                ent.evidence_refs.append(fm.form_id)

    # 5. Cart entity if cart route observed
    cart_tpls = [t for t in templates if any(k in t.route_pattern.lower() for k in ("cart", "basket"))]
    if cart_tpls and "Cart" not in by_name and "Basket" not in by_name:
        by_name["Cart"] = DomainEntity(
            name="Cart",
            attributes={"items": "array"},
            source_routes=[t.route_pattern for t in cart_tpls],
            operations=["read", "update"],
            evidence_source=EvidenceSource.DOM_STRUCTURE,
            evidence_refs=[t.template_id for t in cart_tpls],
            knowledge_status="observed",
            confidence=0.80,
        )

    # 6. Grounded Entity Relationships
    rels: list[EntityRelationship] = []
    seen_rels: set[tuple[str, str, str]] = set()
    names = set(by_name.keys())

    def _add_rel(src: str, tgt: str, rtype: str, refs: list[str], status: Literal["observed", "inferred"] = "observed") -> None:
        if src == tgt or src not in names or tgt not in names:
            return
        k = (src, tgt, rtype)
        if k not in seen_rels:
            seen_rels.add(k)
            rels.append(
                EntityRelationship(
                    source_entity=src,
                    target_entity=tgt,
                    relation_type=rtype,
                    evidence_refs=refs[:4],
                    knowledge_status=status,
                )
            )

    # Foreign-key attribute relationships (e.g., ProductId in BasketItem -> Product)
    for ent in by_name.values():
        for attr in ent.attributes:
            al = attr.lower()
            if al.endswith("id") and len(al) > 2:
                stem = _singularize_pascal(al[:-2])
                if stem in names and stem != ent.name:
                    _add_rel(ent.name, stem, "references", ent.evidence_refs, "observed")

    # Structural e-commerce relationships grounded in observed routes/operations
    cart_name = "Basket" if "Basket" in names else ("Cart" if "Cart" in names else None)
    if "Product" in names and cart_name:
        _add_rel("Product", cart_name, "added_to", by_name["Product"].evidence_refs + by_name[cart_name].evidence_refs, "observed")
    if cart_name and "CheckoutOrder" in names:
        _add_rel(cart_name, "CheckoutOrder", "initiates", by_name[cart_name].evidence_refs + by_name["CheckoutOrder"].evidence_refs, "observed")

    return list(by_name.values()), rels


def _extract_scope_aware_rules(
    controls: list[ControlNode],
    forms_by_id: dict[str, FormContainer],
    route_by_ctrl: dict[str, str],
    observed_rules: list[BusinessRule],
) -> list[BusinessRule]:
    """Scope-aware business rule extraction: deduplicates shared header/footer components site-wide
    without merging unrelated fields across distinct functionalities.
    """
    rules: list[BusinessRule] = []
    seen: set[str] = set()

    # Include observed behavioral rules (4xx API errors, inline validation alerts)
    for r in observed_rules:
        key = (
            f"shared|{r.component_signature}|{r.description}"
            if r.scope == "shared_component" and r.component_signature
            else f"{r.route_pattern}|{r.scope}|{r.description}"
        )
        if key not in seen:
            seen.add(key)
            if r.scope == "shared_component":
                r.route_pattern = "*"
            rules.append(r)

    # Declared HTML constraints with scope awareness
    for c in controls:
        rp = route_by_ctrl.get(c.control_id, "/")
        fm = forms_by_id.get(c.form_id) if c.form_id else None
        is_shared = c.region in ("footer", "header", "nav") or (fm is not None and fm.region in ("footer", "header", "nav"))
        comp_sig = fm.component_signature if (fm and is_shared) else (f"{c.region}|{c.label.lower()[:40]}" if is_shared else None)
        scope: Literal["shared_component", "field"] = "shared_component" if is_shared else "field"
        target_rp = "*" if is_shared else rp
        scope_key_prefix = f"shared|{comp_sig}" if is_shared else f"{rp}|{c.form_id or c.region}|{c.label.lower()[:40]}"

        if c.required:
            desc = f"Field '{c.label}' is required"
            key = f"{scope_key_prefix}|required"
            if key not in seen:
                seen.add(key)
                rules.append(
                    BusinessRule(
                        description=desc,
                        route_pattern=target_rp,
                        scope=scope,
                        rule_kind="declared_html_constraint",
                        component_signature=comp_sig,
                        functionality_name=fm.title if fm else None,
                        field_name=c.label,
                        evidence_source=EvidenceSource.DOM_CONSTRAINT,
                        evidence_refs=[c.control_id],
                        knowledge_status="observed",
                        confidence=0.92,
                    )
                )
        for ck in ("min", "max", "minlength", "maxlength", "pattern", "accept"):
            if ck in c.constraints:
                desc = f"Field '{c.label}' enforces {ck}={c.constraints[ck]}"
                key = f"{scope_key_prefix}|{ck}={c.constraints[ck]}"
                if key not in seen:
                    seen.add(key)
                    rules.append(
                        BusinessRule(
                            description=desc,
                            route_pattern=target_rp,
                            scope=scope,
                            rule_kind="declared_html_constraint",
                            component_signature=comp_sig,
                            functionality_name=fm.title if fm else None,
                            field_name=c.label,
                            evidence_source=EvidenceSource.DOM_CONSTRAINT,
                            evidence_refs=[c.control_id],
                            knowledge_status="observed",
                            confidence=0.92,
                        )
                    )
    return rules


def _infer_category(route_pattern: str, title: str, apis: list[str]) -> str:
    blob = f"{route_pattern} {title} {' '.join(apis)}".lower()
    if _AUTH_RE.search(blob):
        return "authentication"
    if _CART_RE.search(blob):
        return "cart_checkout"
    if any(k in blob for k in ("product", "catalog", "shop", "inventory", "item")):
        return "catalog"
    if _SEARCH_RE.search(blob):
        return "search_filter"
    if any(k in blob for k in ("contact", "feedback", "form", "review")):
        return "form"
    return "interactive"


def _synthesize_functionalities(
    templates: list[PageTemplate],
    substates: list[BehavioralSubState],
    controls_by_id: dict[str, ControlNode],
    forms_by_id: dict[str, FormContainer],
    transitions: list[CausalTransition],
    entities: list[DomainEntity],
) -> list[Functionality]:
    """Multi-functionality semantic discovery: decouples PageTemplate from Functionality so a single
    catalog/dashboard page yields distinct functionalities (catalog browsing, search/filter, sorting,
    cart operations, forms) while deduplicating shared chrome components site-wide.
    """
    subs_by_tpl: dict[str, list[BehavioralSubState]] = defaultdict(list)
    for s in substates:
        subs_by_tpl[s.template_id].append(s)

    trns_by_from: dict[str, list[CausalTransition]] = defaultdict(list)
    for t in transitions:
        trns_by_from[t.from_substate_id].append(t)

    funcs: list[Functionality] = []
    seen_shared_sigs: set[str] = set()

    for tpl in templates:
        t_subs = subs_by_tpl.get(tpl.template_id, [])
        t_sub_ids = [s.substate_id for s in t_subs]
        t_trns = [t for sid in t_sub_ids for t in trns_by_from.get(sid, [])]
        t_ctrls = [controls_by_id[cid] for s in t_subs for cid in s.control_ids if cid in controls_by_id]
        t_forms = [forms_by_id[fid] for s in t_subs for fid in s.form_ids if fid in forms_by_id]
        apis = sorted({ex.endpoint_pattern for t in t_trns for ex in t.api_exchanges if not _INFRA_ENDPOINT_RE.search(ex.endpoint_pattern)})
        ent_names = sorted({e.name for e in entities if any(a in e.source_endpoints for a in apis) or tpl.route_pattern in e.source_routes})
        preconds = ["authenticated_session"] if tpl.auth_state == "authenticated" else []
        if any(s.has_blocking_modal for s in t_subs):
            preconds.append("dismiss_blocking_overlay")

        # 1. Primary page functionality
        name = (tpl.primary_heading or (tpl.headings[0] if tpl.headings else "") or tpl.title or tpl.route_pattern)[:65]
        cat = _infer_category(tpl.route_pattern, name, apis)
        main_ctrls = [c for c in t_ctrls if c.region not in ("footer", "header", "nav")]
        main_cids = list(dict.fromkeys(c.control_id for c in main_ctrls))
        ops = sorted({c.action_type.value for c in main_ctrls}) or ["view"]
        outcomes = sorted({t.outcome for t in t_trns if t.outcome != "failed"})
        demonstrated = any(t.outcome in ("template_changed", "substate_changed", "same_state_effect") for t in t_trns)
        funcs.append(
            Functionality(
                name=name,
                category=cat,
                description=f"{cat.replace('_', ' ').title()} functionality on {tpl.route_pattern} ({len(t_subs)} substate(s), {len(main_cids)} main control(s), {len(apis)} API(s)).",
                route_patterns=[tpl.route_pattern],
                substate_ids=t_sub_ids,
                control_ids=main_cids[:25],
                operations=ops,
                preconditions=preconds,
                observable_outcomes=outcomes,
                api_endpoints=apis,
                entity_names=ent_names,
                evidence_refs=[tpl.template_id] + [t.transition_id for t in t_trns[:4]],
                status="demonstrated" if demonstrated else "observed",
                knowledge_status="observed",
                confidence=0.90 if (apis or demonstrated) else 0.82,
            )
        )

        # 2. Additional distinct functional capabilities on the same page (when evidence-supported)
        def _add_sub_func(sub_name: str, sub_cat: str, matched_ctrls: list[ControlNode], extra_ents: list[str] | None = None) -> None:
            if not matched_ctrls:
                return
            cids = list(dict.fromkeys(c.control_id for c in matched_ctrls))
            sub_trns = [t for t in t_trns if t.control_id in set(cids)]
            sub_apis = sorted({ex.endpoint_pattern for t in sub_trns for ex in t.api_exchanges if not _INFRA_ENDPOINT_RE.search(ex.endpoint_pattern)})
            sub_demo = any(t.outcome in ("template_changed", "substate_changed", "same_state_effect") for t in sub_trns)
            funcs.append(
                Functionality(
                    name=sub_name[:65],
                    category=sub_cat,
                    description=f"Distinct {sub_cat.replace('_', ' ')} capability on {tpl.route_pattern} ({len(cids)} control(s)).",
                    route_patterns=[tpl.route_pattern],
                    substate_ids=t_sub_ids,
                    control_ids=cids[:15],
                    operations=sorted({c.action_type.value for c in matched_ctrls}),
                    preconditions=preconds,
                    observable_outcomes=sorted({t.outcome for t in sub_trns if t.outcome != "failed"}),
                    api_endpoints=sub_apis,
                    entity_names=sorted(set(ent_names) | set(extra_ents or [])),
                    evidence_refs=[tpl.template_id] + cids[:3],
                    status="demonstrated" if sub_demo else "observed",
                    knowledge_status="observed",
                    confidence=0.86 if sub_demo else 0.78,
                )
            )

        # Search / Filtering capability
        search_ctrls = [c for c in t_ctrls if c.region not in ("footer",) and (c.input_type == "search" or _SEARCH_RE.search(c.label))]
        if search_ctrls and cat != "search_filter":
            _add_sub_func(f"Search & Filter ({name})", "search_filter", search_ctrls)

        # Sorting capability
        sort_ctrls = [
            c
            for c in t_ctrls
            if c.action_type == ActionType.SELECT
            and (_SORT_RE.search(c.label) or any(_SORT_RE.search(str(o)) for o in (c.constraints.get("options") or [])))
        ]
        if sort_ctrls:
            _add_sub_func(f"Product Sorting ({name})", "sorting", sort_ctrls)

        # Cart operations on catalog/product pages
        cart_ctrls = [c for c in main_ctrls if _CART_RE.search(c.label)]
        if cart_ctrls and cat != "cart_checkout":
            _add_sub_func(f"Cart Operations ({name})", "cart_checkout", cart_ctrls, extra_ents=["Cart"] if any(e.name == "Cart" for e in entities) else [])

        # Pagination capability
        pag_ctrls = [c for c in main_ctrls if _PAGINATION_RE.search(c.label)]
        if pag_ctrls:
            _add_sub_func(f"Pagination ({name})", "pagination", pag_ctrls)

        # Shared newsletter/subscription form (deduplicated once site-wide!)
        for fm in t_forms:
            if fm.region in ("footer", "header", "nav") and fm.input_control_ids:
                if fm.component_signature not in seen_shared_sigs:
                    seen_shared_sigs.add(fm.component_signature)
                    fm_ctrls = [controls_by_id[cid] for cid in (fm.input_control_ids + fm.submit_control_ids) if cid in controls_by_id]
                    label_hint = "Newsletter Subscription" if _NEWSLETTER_RE.search(fm.title + " " + " ".join(c.label for c in fm_ctrls)) else f"Shared Form ({fm.title})"
                    _add_sub_func(label_hint, "form", fm_ctrls, extra_ents=["NewsletterSubscription"] if "Newsletter" in label_hint else [])

    return funcs


def _synthesize_workflows(
    substates: list[BehavioralSubState],
    transitions: list[CausalTransition],
    entities: list[DomainEntity],
) -> list[Workflow]:
    """Split raw exploration trace into distinct goal-oriented workflows with explicit status."""
    sub_by_id = {s.substate_id: s for s in substates}
    entry_route = substates[0].route_pattern if substates else "/"
    workflows: list[Workflow] = []
    chain: list[CausalTransition] = []

    def _flush(ch: list[CausalTransition]) -> None:
        if not ch:
            return
        routes = list(
            dict.fromkeys(
                [sub_by_id[ch[0].from_substate_id].route_pattern if ch[0].from_substate_id in sub_by_id else "/"]
                + [sub_by_id[t.to_substate_id].route_pattern if t.to_substate_id in sub_by_id else "/" for t in ch]
            )
        )
        apis = sorted({ex.endpoint_pattern for t in ch for ex in t.api_exchanges if not _INFRA_ENDPOINT_RE.search(ex.endpoint_pattern)})
        labels_blob = " ".join(t.control_label for t in ch).lower()
        routes_blob = " ".join(routes).lower()

        if _AUTH_RE.search(labels_blob + " " + routes_blob):
            goal = "User Authentication"
        elif any(k in (labels_blob + " " + routes_blob) for k in ("checkout", "cart", "basket", "add to cart")):
            goal = "Shopping Cart & Checkout Flow"
        elif _SEARCH_RE.search(labels_blob + " " + routes_blob):
            goal = "Search & Catalog Filtering"
        elif any(t.input_payload for t in ch):
            goal = f"Form Submission on {routes[0]}"
        elif len(routes) > 1:
            goal = f"Navigation Flow: {routes[0]} -> {routes[-1]}"
        else:
            goal = f"Interactive Flow on {routes[0]}"

        has_fail = any(t.outcome == "failed" for t in ch)
        has_block = any(t.outcome == "blocked" for t in ch)
        has_effect = any(t.outcome in ("template_changed", "substate_changed", "same_state_effect") for t in ch)
        last_sub = sub_by_id.get(ch[-1].to_substate_id)
        auth_actually_succeeded = (
            (last_sub is not None and last_sub.auth_state == "authenticated")
            or any(200 <= ex.status_code < 300 and _AUTH_RE.search(ex.endpoint_pattern) for t in ch for ex in t.api_exchanges)
        )
        if has_block:
            status: Literal["completed", "partial", "blocked", "inferred"] = "blocked"
        elif has_fail or not has_effect:
            status = "partial"
        elif goal == "User Authentication" and not auth_actually_succeeded:
            status = "partial"
        elif len(ch) < 2 and not any(t.input_payload or t.is_mutating for t in ch):
            status = "partial"
        else:
            status = "completed"
        preconds = []
        first_sub = sub_by_id.get(ch[0].from_substate_id)
        if first_sub and first_sub.auth_state == "authenticated":
            preconds.append("authenticated_session")
        if first_sub and first_sub.has_blocking_modal:
            preconds.append(f"active_overlay:{first_sub.active_overlay_kind or 'modal'}")

        involved_ents = sorted({e.name for e in entities if any(a in e.source_endpoints for a in apis) or any(r in e.source_routes for r in routes)})
        steps = [
            f"{t.action_type.value} '{t.control_label}'"
            + (f" -> {', '.join(f'{e.method} {e.endpoint_pattern} ({e.status_code})' for e in t.api_exchanges)}" if t.api_exchanges else "")
            for t in ch
        ]
        workflows.append(
            Workflow(
                name=f"{goal} ({len(ch)} steps)"[:75],
                goal=goal,
                description=f"{len(ch)}-step workflow across {', '.join(routes)}",
                status=status,
                preconditions=preconds,
                completion_condition=f"Reached {routes[-1]} ({ch[-1].outcome})",
                entities_involved=involved_ents,
                step_transition_ids=[t.transition_id for t in ch],
                step_summaries=steps,
                route_sequence=routes,
                apis_invoked=apis,
                evidence_refs=[t.transition_id for t in ch[:5]],
                contains_mutation=any(t.is_mutating for t in ch),
                completed=(status == "completed"),
            )
        )

    for t in transitions:
        if not chain:
            chain = [t]
            continue
        prev = chain[-1]
        prev_to_route = sub_by_id[prev.to_substate_id].route_pattern if prev.to_substate_id in sub_by_id else "/"
        cur_from_route = sub_by_id[t.from_substate_id].route_pattern if t.from_substate_id in sub_by_id else "/"
        # Split on discontinuity, return to entry route after multi-step journey, completed form submission boundary, or length cap
        discontinuous = prev.to_substate_id != t.from_substate_id
        returned_home = len(chain) >= 2 and cur_from_route == entry_route and prev_to_route == entry_route and not t.workflow_step
        after_form_submit = bool(prev.input_payload) and not t.workflow_step and len(chain) >= 2
        too_long = len(chain) >= 7
        if discontinuous or returned_home or after_form_submit or too_long:
            _flush(chain)
            chain = [t]
        else:
            chain.append(t)
    _flush(chain)
    return workflows


def _extract_risks_and_nfrs(
    controls: list[ControlNode],
    transitions: list[CausalTransition],
    exchanges: list[ApiExchange],
    boundaries: list[CoverageBoundary],
    timing: TimingBreakdown,
    actions_attempted: int,
    actions_succeeded: int,
) -> tuple[list[RiskIndicator], list[NonFunctionalObservation]]:
    risks: list[RiskIndicator] = []
    seen_r: set[str] = set()

    def _add_risk(kind: str, sev: Literal["low", "medium", "high"], rp: str, desc: str, refs: list[str]) -> None:
        k = f"{kind}|{rp}|{desc[:60]}"
        if k not in seen_r and len(risks) < 40:
            seen_r.add(k)
            risks.append(RiskIndicator(kind=kind, severity=sev, route_pattern=rp, description=desc, evidence_refs=refs))

    for t in transitions:
        if t.console_errors:
            _add_risk("console_error", "high", "*", f"Console error after '{t.control_label}': {t.console_errors[0][:100]}", [t.transition_id])
        if t.duration_ms >= 2000.0:
            _add_risk("slow_response", "low", "*", f"Slow interaction ({t.duration_ms:.0f}ms) on '{t.control_label}'", [t.transition_id])

    for ex in exchanges:
        if _INFRA_ENDPOINT_RE.search(ex.endpoint_pattern):
            continue
        if ex.status_code >= 500:
            _add_risk("api_5xx", "high", ex.endpoint_pattern, f"Server error {ex.status_code} on {ex.method} {ex.endpoint_pattern}", [ex.exchange_id])
        elif 400 <= ex.status_code < 500:
            _add_risk("api_4xx", "medium", ex.endpoint_pattern, f"Client rejection {ex.status_code} on {ex.method} {ex.endpoint_pattern}", [ex.exchange_id])

    for b in boundaries:
        if b.kind == "destructive_guard":
            _add_risk("destructive_action", "medium", b.route_pattern, b.detail, [b.boundary_id])
        elif b.kind == "overlay_interception":
            _add_risk("obstructed_control", "medium", b.route_pattern, b.detail, [b.boundary_id])

    nfrs: list[NonFunctionalObservation] = []
    if transitions:
        durs = [t.duration_ms for t in transitions]
        nfrs.append(
            NonFunctionalObservation(
                category="performance",
                metric_name="mean_interaction_latency_ms",
                value=f"{sum(durs)/len(durs):.1f}ms (max {max(durs):.1f}ms)",
                detail=f"Measured across {len(transitions)} recorded transitions",
            )
        )
    if actions_attempted > 0:
        rate = 100.0 * actions_succeeded / actions_attempted
        nfrs.append(
            NonFunctionalObservation(
                category="reliability",
                metric_name="action_execution_success_rate",
                value=f"{rate:.1f}% ({actions_succeeded}/{actions_attempted})",
                detail="Proportion of attempted browser interactions that completed without timeout or error",
            )
        )
    unlabeled = sum(1 for c in controls if c.label.lower() in ("button", "link", "textbox", "combobox"))
    if controls:
        nfrs.append(
            NonFunctionalObservation(
                category="accessibility",
                metric_name="generic_or_missing_label_controls",
                value=f"{unlabeled}/{len(controls)} ({100.0*unlabeled/len(controls):.1f}%)",
                detail="Controls falling back to generic role name due to missing aria-label/label/text",
            )
        )
    x_iframes = sum(1 for b in boundaries if b.kind == "cross_origin_iframe")
    if x_iframes:
        nfrs.append(
            NonFunctionalObservation(
                category="observability",
                metric_name="cross_origin_iframes",
                value=str(x_iframes),
                detail="Cross-origin iframes cannot be introspected due to browser origin security",
            )
        )
    return risks, nfrs


def _build_16_category_audit(
    model_parts: dict[str, Any],
) -> list[KnowledgeCategoryAudit]:
    templates = model_parts["templates"]
    controls = model_parts["controls"]
    substates = model_parts["substates"]
    transitions = model_parts["transitions"]
    entities = model_parts["entities"]
    rels = model_parts["relationships"]
    workflows = model_parts["workflows"]
    rules = model_parts["rules"]
    apis = model_parts["apis"]
    funcs = model_parts["funcs"]
    risks = model_parts["risks"]
    nfrs = model_parts["nfrs"]
    precond_count = sum(len(f.preconditions) for f in funcs) + sum(len(w.preconditions) for w in workflows)
    outcomes_count = sum(1 for t in transitions if t.outcome != "no_effect")

    specs = [
        (1, "Application Type", "observed", 1, 1, f"{model_parts['arch']} ({model_parts['domain']})"),
        (2, "Pages, Routes and Views", "observed" if templates else "unknown", len(templates), len(templates), f"{model_parts['routes_visited']}/{model_parts['routes_discovered']} routes visited"),
        (3, "UI Elements and Components", "observed" if controls else "unknown", len(controls), len(controls), f"{model_parts['forms_count']} form container(s)"),
        (4, "Available Interactions", "observed" if controls else "unknown", sum(1 for c in controls if c.authorized), sum(1 for c in controls if c.executed), "Authorized vs executed interactions"),
        (5, "Functionalities", "observed" if funcs else "unknown", len(funcs), sum(1 for f in funcs if f.evidence_refs), f"{sum(1 for f in funcs if f.status == 'demonstrated')} demonstrated"),
        (6, "Application States", "observed" if substates else "unknown", len(substates), len(substates), "Two-tier template + behavioral substates"),
        (7, "State Transitions", "observed" if transitions else "unknown", len(transitions), len(transitions), "Causal transitions with outcomes"),
        (8, "Data Entities", "observed" if entities else "unknown", len(entities), sum(1 for e in entities if e.evidence_refs), "API + DOM cards + tables + forms"),
        (9, "Relationships and Dependencies", "observed" if rels else "unknown", len(rels), sum(1 for r in rels if r.evidence_refs), "Foreign-key and workflow-grounded links"),
        (10, "Workflows", "observed" if workflows else "unknown", len(workflows), sum(1 for w in workflows if w.evidence_refs), f"{sum(1 for w in workflows if w.status == 'completed')} completed"),
        (11, "Preconditions", "observed" if precond_count else "unknown", precond_count, precond_count, "Auth & overlay preconditions"),
        (12, "Business Rules and Constraints", "observed" if rules else "unknown", len(rules), sum(1 for r in rules if r.evidence_refs), "Scope-aware HTML + observed validation rules"),
        (13, "APIs and Network Interactions", "observed" if apis else "unknown", len(apis), len(apis), "Non-infrastructure XHR/Fetch endpoints"),
        (14, "Action Outcomes and Feedback", "observed" if outcomes_count else "unknown", outcomes_count, outcomes_count, "DOM alerts, dialogs, API status buckets"),
        (15, "Risk Indicators", "observed" if risks else "unknown", len(risks), sum(1 for r in risks if r.evidence_refs), "Console errors, 4xx/5xx, guarded/intercepted controls"),
        (16, "Non-functional Observations", "observed" if nfrs else "unknown", len(nfrs), len(nfrs), "Latency, reliability, accessibility, observability"),
    ]
    return [
        KnowledgeCategoryAudit(
            category_number=num,
            category_name=cname,
            status=st,  # type: ignore[arg-type]
            item_count=cnt,
            evidence_grounded_count=gcnt,
            notes=note,
        )
        for num, cname, st, cnt, gcnt, note in specs
    ]


def _build_phase2_readiness(
    funcs: list[Functionality],
    controls: list[ControlNode],
    rules: list[BusinessRule],
    workflows: list[Workflow],
    risks: list[RiskIndicator],
    unvisited_routes: list[str],
    termination_reason: str,
) -> Phase2ReadinessReport:
    assessments: list[FunctionalityReadiness] = []
    ready = partial = limited = blocked = 0

    for fn in funcs:
        fn_routes = set(fn.route_patterns)
        fn_rules = [r for r in rules if r.route_pattern in fn_routes or r.route_pattern == "*" or r.functionality_name == fn.name]
        fn_wfs = [w for w in workflows if any(r in fn_routes for r in w.route_sequence)]
        fn_risks = [rk for rk in risks if rk.route_pattern in fn_routes or rk.route_pattern == "*"]

        ops_st = "available" if fn.operations else "missing"
        ctl_st = "available" if fn.control_ids else "missing"
        inp_st = "available" if fn_rules else ("partial" if fn.category in ("form", "authentication", "cart_checkout") else "missing")
        pre_st = "available" if fn.preconditions else "partial"
        ent_st = "available" if fn.entity_names else "missing"
        wf_st = "available" if fn_wfs else "missing"
        out_st = "available" if fn.observable_outcomes else "missing"
        ev_st = "available" if (fn.api_endpoints or fn.observable_outcomes) else "partial"
        rsk_st = "available" if fn_risks else "missing"

        lims: list[str] = []
        if not fn.api_endpoints:
            lims.append("No backend JSON API observed (DOM-only verification available)")
        if not fn_rules:
            lims.append("No explicit validation rules or HTML constraints observed")
        if fn.status != "demonstrated":
            lims.append("Observed structurally but not yet behaviorally demonstrated")

        avail_score = sum(1 for s in (ops_st, ctl_st, ent_st, wf_st, out_st, ev_st) if s == "available")
        if fn.status == "blocked":
            overall: Literal["ready", "partial", "limited", "blocked"] = "blocked"
            blocked += 1
        elif avail_score >= 5:
            overall = "ready"
            ready += 1
        elif avail_score >= 3:
            overall = "partial"
            partial += 1
        else:
            overall = "limited"
            limited += 1

        assessments.append(
            FunctionalityReadiness(
                functionality_id=fn.functionality_id,
                functionality_name=fn.name,
                category=fn.category,
                overall_readiness=overall,
                operations_status=ops_st,  # type: ignore[arg-type]
                controls_status=ctl_st,  # type: ignore[arg-type]
                inputs_and_constraints_status=inp_st,  # type: ignore[arg-type]
                preconditions_status=pre_st,  # type: ignore[arg-type]
                entities_status=ent_st,  # type: ignore[arg-type]
                workflow_paths_status=wf_st,  # type: ignore[arg-type]
                outcomes_status=out_st,  # type: ignore[arg-type]
                verification_evidence_status=ev_st,  # type: ignore[arg-type]
                risk_indicators_status=rsk_st,  # type: ignore[arg-type]
                limitations=lims,
            )
        )

    p2_opps = [
        f"[{c.readiness_status}] '{c.label}' ({c.canonical_key.split('|')[0]}): {c.interception_detail or c.block_reason or c.readiness_status}"
        for c in controls
        if c.phase2_opportunity
    ][:20]

    unexplored_reasons: list[str] = []
    if unvisited_routes:
        unexplored_reasons.append(f"{len(unvisited_routes)} discovered route(s) remained unvisited due to {termination_reason}.")
    non_actionable = sum(1 for c in controls if c.readiness_status != "actionable")
    if non_actionable:
        unexplored_reasons.append(f"{non_actionable} control(s) were skipped pre-action due to disabled/intercepted/obstructed/policy readiness.")

    return Phase2ReadinessReport(
        ready_count=ready,
        partial_count=partial,
        limited_count=limited,
        blocked_count=blocked,
        phase2_testing_opportunities=p2_opps,
        unexplored_explanations=unexplored_reasons,
        functionality_assessments=assessments,
    )


def _dedup_boundaries(boundaries: list[CoverageBoundary]) -> list[CoverageBoundary]:
    seen: set[tuple[str, str, str]] = set()
    out: list[CoverageBoundary] = []
    for b in boundaries:
        k = (b.kind, b.route_pattern, b.detail)
        if k not in seen:
            seen.add(k)
            out.append(b)
    return out


def _infer_architecture(templates: list[PageTemplate], exchanges: list[ApiExchange]) -> str:
    if any("/#/" in t.route_pattern for t in templates):
        return "spa_hash"
    if exchanges:
        return "hybrid_api_app"
    return "ssr_mpa"


async def synthesize_application_model(
    config: ExplorationConfig,
    duration_s: float,
    termination_reason: str,
    templates: list[PageTemplate],
    substates: list[BehavioralSubState],
    controls: list[ControlNode],
    forms: list[FormContainer],
    transitions: list[CausalTransition],
    exchanges: list[ApiExchange],
    observed_rules: list[BusinessRule],
    boundaries: list[CoverageBoundary],
    discovered_routes: set[str],
    visited_routes: set[str],
    actions_attempted: int,
    actions_succeeded: int,
    auth_scope: Literal["anonymous", "authenticated_attempted", "authenticated_verified"] = "anonymous",
    actions_failed: int = 0,
    actions_blocked: int = 0,
    timing: TimingBreakdown | None = None,
    llm: HybridLLMClient | None = None,
) -> ApplicationModelV5:
    controls_by_id = {c.control_id: c for c in controls}
    forms_by_id = {f.form_id: f for f in forms}
    route_by_ctrl: dict[str, str] = {}
    for s in substates:
        for cid in s.control_ids:
            route_by_ctrl[cid] = s.route_pattern

    entities, relationships = _extract_entities_and_relationships(exchanges, templates, forms, controls_by_id)
    rules = _extract_scope_aware_rules(controls, forms_by_id, route_by_ctrl, observed_rules)
    funcs = _synthesize_functionalities(templates, substates, controls_by_id, forms_by_id, transitions, entities)
    workflows = _synthesize_workflows(substates, transitions, entities)
    clean_boundaries = _dedup_boundaries(boundaries)

    # Link related_functionalities back onto entities
    for ent in entities:
        ent.related_functionalities = sorted({f.name for f in funcs if ent.name in f.entity_names})

    unique_apis: dict[tuple[str, str, int], ApiExchange] = {}
    for ex in exchanges:
        if _INFRA_ENDPOINT_RE.search(ex.endpoint_pattern):
            continue
        unique_apis.setdefault((ex.method, ex.endpoint_pattern, ex.status_code), ex)
    api_list = list(unique_apis.values())

    timing_obj = timing or TimingBreakdown(total_seconds=duration_s)
    risks, nfrs = _extract_risks_and_nfrs(controls, transitions, exchanges, clean_boundaries, timing_obj, actions_attempted, actions_succeeded)

    auth_ctrls = [c for c in controls if c.authorized]
    exec_sa = sum(1 for c in auth_ctrls if c.executed)
    unique_auth_keys = {c.canonical_key for c in auth_ctrls}
    unique_exec_keys = {c.canonical_key for c in auth_ctrls if c.executed}

    cov = CoverageMetrics(
        routes_discovered=len(discovered_routes),
        routes_visited=len(visited_routes),
        route_coverage=round(len(visited_routes) / len(discovered_routes), 4) if discovered_routes else 0.0,
        templates_discovered=len(templates),
        substates_discovered=len(substates),
        controls_discovered_total=len(controls),
        state_actions_authorized=len(auth_ctrls),
        state_actions_executed=exec_sa,
        state_action_coverage=round(exec_sa / len(auth_ctrls), 4) if auth_ctrls else 0.0,
        unique_controls_authorized=len(unique_auth_keys),
        unique_controls_executed=len(unique_exec_keys),
        unique_control_coverage=round(len(unique_exec_keys) / len(unique_auth_keys), 4) if unique_auth_keys else 0.0,
        forms_discovered=len(forms),
        forms_completed=sum(1 for f in forms if f.completed),
        api_endpoints_discovered=len(api_list),
        actions_attempted=actions_attempted,
        actions_succeeded=actions_succeeded,
        actions_failed=actions_failed,
        actions_blocked=actions_blocked,
        workflows_completed=sum(1 for w in workflows if w.status == "completed"),
        workflows_partial=sum(1 for w in workflows if w.status == "partial"),
        workflows_blocked=sum(1 for w in workflows if w.status == "blocked"),
    )

    arch = _infer_architecture(templates, api_list)
    cats = {f.category for f in funcs}
    domain = "e_commerce" if ("cart_checkout" in cats or "catalog" in cats) else "web_application"
    summary = (
        f"{arch} ({domain}) with {len(templates)} page template(s), {len(substates)} behavioral substate(s), "
        f"{len(funcs)} functionality(ies), {len(entities)} entity(ies), {len(workflows)} workflow(s), "
        f"{len(api_list)} API endpoint(s), and {len(rules)} rule(s)."
    )

    # Evidence-grounded post-crawl LLM synthesis with strict acceptance accounting
    if llm and llm.enabled:
        digest = {
            "target_url": config.target_url,
            "architecture": arch,
            "templates": [{"route": t.route_pattern, "primary_heading": t.primary_heading, "title": t.title} for t in templates[:15]],
            "functionalities": [{"id": f.functionality_id, "name": f.name, "category": f.category, "routes": f.route_patterns} for f in funcs[:15]],
            "entities": [{"name": e.name, "attributes": e.attributes, "endpoints": e.source_endpoints} for e in entities[:12]],
            "rules": [r.description for r in rules[:12]],
            "workflows": [{"id": w.workflow_id, "name": w.name, "steps": w.step_summaries[:5]} for w in workflows[:10]],
        }
        enriched, rec = await llm.synthesize_post_crawl_model(digest)
        if isinstance(enriched, dict) and rec is not None:
            applied: list[str] = []
            if isinstance(enriched.get("domain"), str) and enriched["domain"].strip():
                new_dom = re.sub(r"[^a-z0-9_]+", "_", enriched["domain"].strip().lower()).strip("_")[:50]
                if new_dom and new_dom != domain:
                    domain = new_dom
                    applied.append(f"domain->{domain}")
            if isinstance(enriched.get("summary"), str) and len(enriched["summary"].strip()) >= 15:
                summary = enriched["summary"].strip()[:280]
                applied.append("summary_refined")
            fn_renames = enriched.get("functionality_renames") or {}
            if isinstance(fn_renames, dict):
                for f in funcs:
                    if f.functionality_id in fn_renames and isinstance(fn_renames[f.functionality_id], str):
                        new_n = fn_renames[f.functionality_id].strip()[:65]
                        if new_n and new_n != f.name:
                            f.name = new_n
                            applied.append(f"func:{f.functionality_id}->{new_n}")
            renames = enriched.get("entity_renames") or {}
            if isinstance(renames, dict):
                for e in entities:
                    if e.name in renames and isinstance(renames[e.name], str):
                        new_e = renames[e.name].strip()[:50]
                        if new_e and new_e != e.name:
                            old_e = e.name
                            e.name = new_e
                            applied.append(f"entity:{old_e}->{new_e}")
            wf_names = enriched.get("workflow_names") or {}
            if isinstance(wf_names, dict):
                for w in workflows:
                    if w.workflow_id in wf_names and isinstance(wf_names[w.workflow_id], str):
                        new_w = wf_names[w.workflow_id].strip()[:75]
                        if new_w and new_w != w.name:
                            w.name = new_w
                            applied.append(f"workflow:{w.workflow_id}->{new_w}")
            # Accept ONLY relationships between already-observed entities (reject hallucinated entities!)
            valid_ent_names = {e.name for e in entities}
            inferred_rels = enriched.get("inferred_relationships") or []
            if isinstance(inferred_rels, list):
                existing_rel_keys = {(r.source_entity, r.target_entity, r.relation_type) for r in relationships}
                for ir in inferred_rels[:8]:
                    if not isinstance(ir, dict):
                        continue
                    src = str(ir.get("source") or "").strip()
                    tgt = str(ir.get("target") or "").strip()
                    rtype = str(ir.get("relation") or "").strip()[:30]
                    if src in valid_ent_names and tgt in valid_ent_names and src != tgt and rtype:
                        if (src, tgt, rtype) not in existing_rel_keys:
                            existing_rel_keys.add((src, tgt, rtype))
                            relationships.append(
                                EntityRelationship(
                                    source_entity=src,
                                    target_entity=tgt,
                                    relation_type=rtype,
                                    evidence_refs=[rec.invocation_id],
                                    knowledge_status="inferred",
                                )
                            )
                            applied.append(f"rel:{src}-{rtype}->{tgt}")
            if applied:
                rec.accepted = True
                rec.changes_applied = applied
            else:
                rec.status = "schema_rejected"
                rec.rejected_reason = "no_valid_grounded_changes"

    unvisited = sorted(discovered_routes - visited_routes)
    audit_16 = _build_16_category_audit(
        {
            "arch": arch,
            "domain": domain,
            "templates": templates,
            "controls": controls,
            "forms_count": len(forms),
            "substates": substates,
            "transitions": transitions,
            "entities": entities,
            "relationships": relationships,
            "workflows": workflows,
            "rules": rules,
            "apis": api_list,
            "funcs": funcs,
            "risks": risks,
            "nfrs": nfrs,
            "routes_discovered": len(discovered_routes),
            "routes_visited": len(visited_routes),
        }
    )
    readiness = _build_phase2_readiness(funcs, controls, rules, workflows, risks, unvisited, termination_reason)

    return ApplicationModelV5(
        target_url=config.target_url,
        mode=config.mode,
        auth_scope=auth_scope,
        finished_at=utc_now(),
        duration_seconds=duration_s,
        llm_requests=llm.requests_used if llm else 0,
        llm_invocations=list(llm.invocations) if llm else [],
        termination_reason=termination_reason,
        architecture=arch,
        domain=domain,
        summary=summary,
        templates=templates,
        substates=substates,
        controls=controls,
        forms=forms,
        transitions=transitions,
        api_endpoints=api_list,
        entities=entities,
        entity_relationships=relationships,
        business_rules=rules,
        functionalities=funcs,
        workflows=workflows,
        risk_indicators=risks,
        non_functional_observations=nfrs,
        coverage_boundaries=clean_boundaries,
        unvisited_routes=unvisited,
        coverage=cov,
        timing=timing_obj,
        knowledge_audit_16=audit_16,
        phase2_readiness=readiness,
    )
