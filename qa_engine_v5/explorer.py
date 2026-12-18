from __future__ import annotations

import re
import time
import uuid
from typing import Any

from playwright.async_api import Locator, Page

from .browser import BrowserSessionV5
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
    EvidenceSource,
    ExplorationConfig,
    FormContainer,
    MutationRisk,
    PageTemplate,
    TimingBreakdown,
)
from .perception import PerceptionResult, perceive_page
from .profiler import synthesize_application_model
from .state import api_status_bucket, compute_substate_id, compute_template_id, normalize_route_pattern

_SUCCESS_ALERT_RE = re.compile(r"\b(successfully|thank you|subscribed|welcome|order .* created|logged in)\b", re.I)
_DISMISS_LABEL_RE = re.compile(r"\b(close|dismiss|cancel|accept|got it|ok|no thanks|skip)\b", re.I)
_WORKFLOW_ADVANCE_RE = re.compile(
    r"\b(add to cart|add to basket|cart|basket|checkout|proceed|continue|next|view product|search|filter|sort|login|sign in|register|submit|save|review)\b",
    re.I,
)
_SIGNUP_RE = re.compile(r"\b(register|sign\s*up|signup|create account|not yet a customer)\b", re.I)
_LOGIN_RE = re.compile(r"\b(log\s*in|sign\s*in|signin|login)\b", re.I)
_PRIMARY_SUBMIT_RE = re.compile(r"\b(log\s*in|sign\s*in|register|sign\s*up|submit|save|continue|create|send|confirm)\b", re.I)
_SECONDARY_AUTH_RE = re.compile(r"\b(passkey|google|github|oauth|sso|forgot|reset|cancel|toggle|switch)\b", re.I)


def _default_field_value(ctrl: ControlNode, auth_creds: dict[str, str] | None = None) -> str:
    lbl = ctrl.label.lower()
    itype = (ctrl.input_type or "").lower()
    if auth_creds:
        if itype == "password" or "password" in lbl:
            if auth_creds.get("password"):
                return auth_creds["password"]
        if itype == "text" and "user" in lbl and "email" not in lbl and auth_creds.get("username_handle"):
            return auth_creds["username_handle"]
        if itype in ("email", "text") and any(k in lbl for k in ("user", "email", "login", "account")):
            if auth_creds.get("username"):
                return auth_creds["username"]
    if itype == "email" or "email" in lbl:
        return "qa.tester@example.com"
    if itype == "password" or "password" in lbl:
        return "QaPass123!"
    if itype == "number" or any(k in lbl for k in ("qty", "quantity", "amount", "price", "count", "age")):
        min_v = ctrl.constraints.get("min")
        try:
            return str(max(1, int(float(min_v)))) if min_v is not None else "1"
        except Exception:
            return "1"
    if itype == "tel" or "phone" in lbl:
        return "5551234567"
    if itype == "url" or "website" in lbl:
        return "https://example.com"
    if itype == "date":
        return "2026-06-15"
    if "zip" in lbl or "postal" in lbl:
        return "521139"
    if "first" in lbl:
        return "QA"
    if "last" in lbl:
        return "Tester"
    if "name" in lbl:
        return "QA Tester"
    if "search" in lbl or "query" in lbl:
        return "test"
    if "promo" in lbl or "coupon" in lbl:
        return "SAVE10"
    return "QA sample input"


async def _resolve_locator(page: Page, ctrl: ControlNode) -> Locator | None:
    for spec in ctrl.locators:
        try:
            if spec.strategy == "testid":
                loc = page.locator(f'[data-testid="{spec.value}"], [data-test="{spec.value}"], [data-qa="{spec.value}"]').first
            elif spec.strategy == "id":
                loc = page.locator(f"#{spec.value}").first
            elif spec.strategy == "aria" and spec.role and spec.name:
                loc = page.get_by_role(spec.role, name=re.compile(re.escape(spec.name), re.I)).first  # type: ignore[arg-type]
            elif spec.strategy == "href":
                loc = page.locator(f'a[href="{spec.value}"]').first
            else:
                loc = page.locator(spec.value).first
            if await loc.count() > 0:
                return loc
        except Exception:
            continue
    return None


class WorkflowExplorerV5:
    """Goal-Driven Atomic Form, Readiness-Aware & Safe-Snapshot Explorer (Phase 1 V5.1)."""

    def __init__(self, config: ExplorationConfig, progress_callback: Any | None = None) -> None:
        self.config = config
        self.budgets = config.budgets
        self.progress_callback = progress_callback
        self._last_frame_ts: float = 0.0
        self.llm = (
            HybridLLMClient(
                model=config.llm_model,
                max_requests=self.budgets.max_llm_requests,
                timeout_s=self.budgets.llm_timeout_seconds,
            )
            if config.mode == "hybrid"
            else None
        )

        self.templates: dict[str, PageTemplate] = {}
        self.substates: dict[str, BehavioralSubState] = {}
        self.controls: dict[str, ControlNode] = {}
        self.forms: dict[str, FormContainer] = {}
        self.transitions: list[CausalTransition] = []
        self.all_exchanges: list[ApiExchange] = []
        self.boundaries: list[CoverageBoundary] = []
        self.observed_rules: list[BusinessRule] = []
        self.discovered_urls: dict[str, str] = {}
        self.visited_routes: set[str] = set()
        self.executed_canonical_keys: set[str] = set()
        self.failed_canonical_keys: set[str] = set()
        self.completed_form_signatures: set[str] = set()
        self.form_escape_retries: dict[str, int] = {}
        self.clean_snapshots: dict[str, dict[str, Any]] = {}

        self.actions_attempted = 0
        self.actions_succeeded = 0
        self.actions_failed = 0
        self.actions_blocked = 0
        self.auth_scope: str = "authenticated_attempted" if config.auth_credentials else "anonymous"
        self.auto_signup_credentials: dict[str, str] | None = None
        self._was_authenticated: bool = False
        self.timing = TimingBreakdown()

    def _effective_credentials(self) -> dict[str, str] | None:
        return self.config.auth_credentials or self.auto_signup_credentials

    async def _perceive(self, session: BrowserSessionV5) -> PerceptionResult:
        assert session.page is not None
        t0 = time.perf_counter()
        perc = await perceive_page(session.page, session.allowed_origin, self.budgets.max_repeat_samples)
        self.timing.perception_seconds += time.perf_counter() - t0
        return perc

    def _register_perception(
        self,
        perc: PerceptionResult,
        status_bucket: str = "none",
        structural_depth: int = 0,
        workflow_depth: int = 0,
        is_mutated_branch: bool = False,
    ) -> BehavioralSubState:
        if perc.auth_state == "authenticated" and self._effective_credentials():
            self.auth_scope = "authenticated_verified"
        if perc.auth_state == "authenticated" and not self._was_authenticated:
            self._was_authenticated = True
            # Unlock header/nav/menu controls so newly visible authenticated menu items get discovered
            self.executed_canonical_keys = {
                k for k in self.executed_canonical_keys if not any(seg in k for seg in ("|header|", "|nav|", "|menu|"))
            }

        tpl_id = compute_template_id(perc.route_pattern, perc.landmark_signature, perc.auth_state)
        if tpl_id not in self.templates:
            self.templates[tpl_id] = PageTemplate(
                template_id=tpl_id,
                route_pattern=perc.route_pattern,
                representative_url=perc.url,
                title=perc.title,
                primary_heading=perc.primary_heading,
                landmark_signature=perc.landmark_signature,
                auth_state=perc.auth_state,  # type: ignore[arg-type]
                headings=perc.headings,
                heading_regions=perc.heading_regions,
                repeat_groups_capped=perc.repeat_groups_capped,
                card_schemas=perc.card_schemas,
                table_schemas=perc.table_schemas,
                visit_count=1,
            )
        else:
            tpl = self.templates[tpl_id]
            tpl.visit_count += 1
            if not tpl.card_schemas and perc.card_schemas:
                tpl.card_schemas = perc.card_schemas
            if not tpl.table_schemas and perc.table_schemas:
                tpl.table_schemas = perc.table_schemas

        sub_id = compute_substate_id(
            template_id=tpl_id,
            active_modal_title=perc.active_modal_title,
            selected_tabs=perc.selected_tabs,
            alert_messages=perc.alerts,
            status_bucket=status_bucket,
            active_overlay_kind=perc.active_overlay_kind,
        )
        self.visited_routes.add(perc.route_pattern)
        for u in perc.discovered_internal_urls:
            rp = normalize_route_pattern(u)
            self.discovered_urls.setdefault(rp, u)
        self.boundaries.extend(perc.boundaries)

        if sub_id not in self.substates:
            ctrl_ids: list[str] = []
            for c in perc.controls:
                self.controls[c.control_id] = c
                ctrl_ids.append(c.control_id)
            form_ids: list[str] = []
            for f in perc.forms:
                if f.form_id not in self.forms:
                    self.forms[f.form_id] = f
                form_ids.append(f.form_id)
            self.substates[sub_id] = BehavioralSubState(
                substate_id=sub_id,
                template_id=tpl_id,
                route_pattern=perc.route_pattern,
                representative_url=perc.url,
                auth_state=perc.auth_state,  # type: ignore[arg-type]
                active_modal_title=perc.active_modal_title,
                active_overlay_kind=perc.active_overlay_kind,
                has_blocking_modal=perc.has_blocking_modal,
                selected_tabs=perc.selected_tabs,
                alert_messages=perc.alerts,
                api_status_bucket=status_bucket,
                control_ids=ctrl_ids,
                form_ids=form_ids,
                is_mutated_branch=is_mutated_branch,
                depth=max(structural_depth, workflow_depth),
                structural_depth=structural_depth,
                workflow_depth=workflow_depth,
            )
        else:
            # Refresh live control_ids on existing substate so DOM mutations (e.g. live search/filter hiding links) never leave stale hidden controls!
            refreshed_cids: list[str] = []
            existing_by_key = {
                self.controls[cid].canonical_key: cid
                for cid in self.substates[sub_id].control_ids
                if cid in self.controls
            }
            for c in perc.controls:
                prev_cid = existing_by_key.get(c.canonical_key)
                if prev_cid and prev_cid in self.controls:
                    # Preserve attempt/executed counters while updating live readiness/obstruction
                    prev_c = self.controls[prev_cid]
                    prev_c.readiness_status = c.readiness_status
                    prev_c.obstructed_by_modal = c.obstructed_by_modal
                    prev_c.interception_detail = c.interception_detail
                    refreshed_cids.append(prev_cid)
                else:
                    self.controls[c.control_id] = c
                    refreshed_cids.append(c.control_id)
            self.substates[sub_id].control_ids = refreshed_cids
        return self.substates[sub_id]

    async def _execute_control(
        self,
        session: BrowserSessionV5,
        ctrl: ControlNode,
        value: str | None = None,
        recheck_disabled: bool = False,
    ) -> tuple[bool, list[ApiExchange], list[str], list[str], float, str | None]:
        assert session.page is not None
        t0 = time.perf_counter()
        self.actions_attempted += 1
        ctrl.attempts += 1

        if ctrl.readiness_status != "actionable" and not (recheck_disabled and ctrl.readiness_status == "disabled"):
            self.actions_blocked += 1
            ctrl.last_outcome = f"blocked:{ctrl.readiness_status}"
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            ctrl.last_duration_ms = dur_ms
            return False, [], [], [], dur_ms, f"readiness:{ctrl.readiness_status}"

        loc = await _resolve_locator(session.page, ctrl)
        if loc is None:
            self.actions_failed += 1
            ctrl.last_outcome = "failed:locator_not_found"
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            ctrl.last_duration_ms = dur_ms
            return False, [], ["locator_not_found"], [], dur_ms, "locator_not_found"

        if recheck_disabled:
            try:
                if await loc.is_disabled(timeout=1000):
                    self.actions_blocked += 1
                    ctrl.last_outcome = "blocked:still_disabled_after_fill"
                    dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    ctrl.last_duration_ms = dur_ms
                    return False, [], [], [], dur_ms, "readiness:disabled"
            except Exception:
                pass

        session.begin_window()
        ok = False
        fail_reason: str | None = None
        try:
            if ctrl.action_type == ActionType.FILL:
                fill_val = value if value is not None else _default_field_value(ctrl)
                await loc.fill(fill_val, timeout=3000)
                if ctrl.form_id is None and (ctrl.input_type or "text") in ("text", "search", "email", "url"):
                    # Standalone non-form inputs (e.g., TodoMVC / search boxes) often submit on Enter
                    try:
                        await loc.press("Enter", timeout=1500)
                    except Exception:
                        pass
                ok = True
            elif ctrl.action_type == ActionType.SELECT:
                if ctrl.tag == "select":
                    opts = ctrl.constraints.get("options") or []
                    if len(opts) > 1:
                        await loc.select_option(index=1, timeout=3000)
                    elif opts:
                        await loc.select_option(index=0, timeout=3000)
                    ok = True
                else:
                    # Generalized ARIA combobox (Angular mat-select, MUI Select, Radix, etc.)
                    await loc.click(timeout=3000)
                    await session.page.wait_for_timeout(250)
                    opt_loc = session.page.locator('[role="option"], mat-option').first
                    if await opt_loc.count() > 0:
                        await opt_loc.click(timeout=3000)
                        ok = True
                    else:
                        await session.page.keyboard.press("ArrowDown")
                        await session.page.keyboard.press("Enter")
                        ok = True
            elif ctrl.action_type == ActionType.CHECK:
                await loc.check(timeout=3000)
                ok = True
            else:
                try:
                    await loc.scroll_into_view_if_needed(timeout=1200)
                except Exception:
                    pass
                await loc.click(timeout=3000)
                ok = True
        except Exception as exc:
            ok = False
            fail_reason = str(exc).splitlines()[0][:120]

        exchanges, console_errs, dialogs = await session.end_window(settle_ms=280)
        for ex in exchanges:
            ex.triggered_by_action_id = ctrl.control_id
            self.all_exchanges.append(ex)

        dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        self.timing.interaction_seconds += dur_ms / 1000.0
        ctrl.last_duration_ms = dur_ms

        if ok:
            self.actions_succeeded += 1
            ctrl.executed = True
            ctrl.last_outcome = "succeeded"
            self.executed_canonical_keys.add(ctrl.canonical_key)
        else:
            self.actions_failed += 1
            ctrl.last_outcome = f"failed:{fail_reason or 'interaction_error'}"
            self.failed_canonical_keys.add(ctrl.canonical_key)

        return ok, exchanges, console_errs, dialogs, dur_ms, fail_reason

    async def _complete_form_atomically(
        self,
        session: BrowserSessionV5,
        current_sub: BehavioralSubState,
        form: FormContainer,
        t_start: float,
    ) -> BehavioralSubState:
        assert session.page is not None
        form_sig = form.component_signature or form.form_id
        if form.region in ("footer", "header", "nav") and form_sig in self.completed_form_signatures:
            form.completed = True
            return current_sub

        # Detect whether this form is a signup/registration form vs login form
        pw_inputs = [
            self.controls[cid]
            for cid in form.input_control_ids
            if cid in self.controls and (self.controls[cid].input_type == "password" or "password" in self.controls[cid].label.lower())
        ]
        form_blob = f"{form.route_pattern} {form.title} " + " ".join(
            self.controls[sid].label for sid in form.submit_control_ids if sid in self.controls
        )
        is_signup_form = bool(_SIGNUP_RE.search(form_blob) or len(pw_inputs) >= 2)
        is_login_form = bool(pw_inputs and not is_signup_form and _LOGIN_RE.search(form_blob))

        # Auto-signup fallback: if on a login form with NO credentials yet and an unvisited signup link exists, visit signup first!
        if is_login_form and not self._effective_credentials():
            signup_link = next(
                (
                    self.controls[cid]
                    for cid in current_sub.control_ids
                    if cid in self.controls
                    and self.controls[cid].authorized
                    and self.controls[cid].readiness_status == "actionable"
                    and self.controls[cid].href
                    and _SIGNUP_RE.search(f"{self.controls[cid].label} {self.controls[cid].href}")
                    and normalize_route_pattern(self.controls[cid].href) not in self.visited_routes
                ),
                None,
            )
            if signup_link is not None:
                ok_s, ex_s, cerr_s, dlg_s, dur_s, fr_s = await self._execute_control(session, signup_link)
                perc_s = await self._perceive(session)
                next_s = self._register_perception(
                    perc_s,
                    status_bucket=api_status_bucket([e.status_code for e in ex_s]),
                    structural_depth=current_sub.structural_depth,
                    workflow_depth=current_sub.workflow_depth + 1,
                )
                self.transitions.append(
                    CausalTransition(
                        from_substate_id=current_sub.substate_id,
                        to_substate_id=next_s.substate_id,
                        control_id=signup_link.control_id,
                        control_label=signup_link.label,
                        action_type=signup_link.action_type,
                        api_exchanges=ex_s,
                        dialogs_observed=dlg_s,
                        console_errors=cerr_s,
                        dom_alerts_after=perc_s.alerts,
                        outcome="template_changed" if next_s.template_id != current_sub.template_id else "substate_changed",
                        failure_reason=fr_s,
                        workflow_step=True,
                        duration_ms=dur_s,
                    )
                )
                return next_s

        # If all form inputs are currently intercepted/obstructed by a stray overlay, dismiss overlay via Escape ONCE instead of looping
        actionable_inputs = [
            cid for cid in form.input_control_ids
            if cid in self.controls and self.controls[cid].authorized and self.controls[cid].readiness_status == "actionable"
        ]
        if form.input_control_ids and not actionable_inputs:
            retries = self.form_escape_retries.get(form.form_id, 0)
            if retries >= 1:
                form.completed = True
                return current_sub
            self.form_escape_retries[form.form_id] = retries + 1
            try:
                await session.page.keyboard.press("Escape")
                await session.page.wait_for_timeout(250)
                perc_clr = await self._perceive(session)
                return self._register_perception(
                    perc_clr,
                    structural_depth=current_sub.structural_depth,
                    workflow_depth=current_sub.workflow_depth,
                    is_mutated_branch=current_sub.is_mutated_branch,
                )
            except Exception:
                form.completed = True
                return current_sub

        self.completed_form_signatures.add(form_sig)
        form.submitted_attempts += 1
        payload_used: dict[str, str] = {}
        signup_creds_candidate: dict[str, str] | None = None
        if is_signup_form and not self._effective_credentials():
            rand_hex = uuid.uuid4().hex[:6]
            signup_creds_candidate = {
                "username": f"qa.auto.{rand_hex}@example.com",
                "username_handle": f"qa_auto_{rand_hex}",
                "password": "QaPass123!Auto",
            }
        active_creds = signup_creds_candidate or self._effective_credentials()

        async def _fill_and_submit(override_values: dict[str, str] | None = None) -> tuple[BehavioralSubState, list[ApiExchange], list[str]]:
            nonlocal current_sub
            for cid in form.input_control_ids:
                if self._budget_hit(t_start):
                    break
                c = self.controls.get(cid)
                if not c or not c.authorized or c.readiness_status != "actionable":
                    continue
                if c.action_type == ActionType.CHECK and "remember" in c.label.lower():
                    continue
                val = (override_values or {}).get(c.label) or _default_field_value(c, active_creds)
                payload_used[c.label] = "***REDACTED***" if (c.input_type == "password" or "password" in c.label.lower()) else val
                await self._execute_control(session, c, value=val)

            # Pick the primary submit button (prefer type="submit" & primary action labels; allow reactive disabled buttons to be re-checked post-fill!)
            submit_cands = [
                self.controls[sid]
                for sid in form.submit_control_ids
                if sid in self.controls
                and self.controls[sid].authorized
                and self.controls[sid].tag != "a"
                and self.controls[sid].role != "switch"
                and not _SECONDARY_AUTH_RE.search(self.controls[sid].label)
                and self.controls[sid].readiness_status in ("actionable", "disabled")
            ]
            submit_cands.sort(
                key=lambda sc: (
                    1 if sc.action_type == ActionType.SUBMIT else 0,
                    1 if _PRIMARY_SUBMIT_RE.search(sc.label) else 0,
                    1 if sc.readiness_status == "actionable" else 0,
                ),
                reverse=True,
            )
            submit_ctrl = submit_cands[0] if submit_cands else None

            if submit_ctrl is None or self._budget_hit(t_start):
                form.completed = True
                return current_sub, [], []

            ok, exchanges, cerrs, dialogs, dur_ms, fail_reason = await self._execute_control(
                session, submit_ctrl, recheck_disabled=True
            )
            perc_after = await self._perceive(session)
            s_bucket = api_status_bucket([ex.status_code for ex in exchanges])
            is_mut = any(ex.is_mutating for ex in exchanges) or submit_ctrl.mutation_risk == MutationRisk.STATE_MUTATING
            next_sub = self._register_perception(
                perc_after,
                status_bucket=s_bucket,
                structural_depth=current_sub.structural_depth,
                workflow_depth=current_sub.workflow_depth + 1,
                is_mutated_branch=current_sub.is_mutated_branch or is_mut,
            )

            outcome = (
                "blocked"
                if (fail_reason and fail_reason.startswith("readiness:"))
                else "failed"
                if not ok
                else "template_changed"
                if next_sub.template_id != current_sub.template_id
                else "substate_changed"
                if next_sub.substate_id != current_sub.substate_id
                else "same_state_effect"
            )
            self.transitions.append(
                CausalTransition(
                    from_substate_id=current_sub.substate_id,
                    to_substate_id=next_sub.substate_id,
                    control_id=submit_ctrl.control_id,
                    control_label=submit_ctrl.label,
                    action_type=submit_ctrl.action_type,
                    input_payload=dict(payload_used),
                    api_exchanges=exchanges,
                    dialogs_observed=dialogs,
                    console_errors=cerrs,
                    dom_alerts_after=perc_after.alerts,
                    outcome=outcome,
                    failure_reason=fail_reason,
                    is_mutating=is_mut,
                    workflow_step=True,
                    duration_ms=dur_ms,
                )
            )
            # If auto-signup succeeded without 4xx, save credentials for immediate auto-login!
            if ok and signup_creds_candidate and s_bucket != "client_4xx":
                self.auto_signup_credentials = signup_creds_candidate
                self.auth_scope = "authenticated_attempted"
            return next_sub, exchanges, perc_after.alerts

        prior_alerts = set(current_sub.alert_messages)
        next_sub, exchanges, dom_alerts = await _fill_and_submit()
        new_dom_alerts = [a for a in dom_alerts if a not in prior_alerts]

        # Record 4xx API validation errors or inline DOM alerts as observed behavioral rules
        # Also detect successful signup + immediate auto-login if redirected to /login
        if is_signup_form and signup_creds_candidate and self.auto_signup_credentials:
            # Allow /login form to be re-attempted with the newly created account
            for f in self.forms.values():
                if _LOGIN_RE.search(f"{f.route_pattern} {f.title}"):
                    f.completed = False
        val_errors: list[str] = []
        for ex in exchanges:
            if 400 <= ex.status_code < 500:
                for ve in ex.validation_errors or ([ex.error_message] if ex.error_message else []):
                    val_errors.append(ve)
                    self.observed_rules.append(
                        BusinessRule(
                            description=f"API {ex.endpoint_pattern} ({ex.status_code}) validation: {ve}",
                            route_pattern=form.route_pattern,
                            scope="functionality",
                            rule_kind="observed_behavior",
                            functionality_name=form.title,
                            evidence_source=EvidenceSource.API_ERROR,
                            evidence_refs=[ex.exchange_id],
                            verified_message=ve,
                            confidence=0.95,
                        )
                    )
        for al in new_dom_alerts:
            if _SUCCESS_ALERT_RE.search(al):
                continue
            val_errors.append(al)
            self.observed_rules.append(
                BusinessRule(
                    description=f"Form '{form.title}' validation feedback: {al}",
                    route_pattern=form.route_pattern,
                    scope="shared_component" if form.region in ("footer", "header", "nav") else "functionality",
                    rule_kind="observed_behavior",
                    component_signature=form.component_signature,
                    functionality_name=form.title,
                    evidence_source=EvidenceSource.DOM_CONSTRAINT,
                    evidence_refs=[form.form_id],
                    verified_message=al,
                    confidence=0.90,
                )
            )

        if val_errors and self.llm and self.llm.enabled and not self._budget_hit(t_start):
            field_specs = [
                {
                    "label": self.controls[cid].label,
                    "type": self.controls[cid].input_type or self.controls[cid].tag,
                    "required": self.controls[cid].required,
                    "constraints": self.controls[cid].constraints,
                }
                for cid in form.input_control_ids
                if cid in self.controls
            ]
            revised = await self.llm.suggest_form_payload(form.title, field_specs, val_errors)
            if revised:
                next_sub, _, _ = await _fill_and_submit(override_values=revised)

        form.completed = True
        return next_sub

    def _budget_hit(self, t_start: float) -> str | None:
        if (time.perf_counter() - t_start) >= self.budgets.max_duration_seconds:
            return "duration_budget_reached"
        if self.actions_attempted >= self.budgets.max_actions:
            return "action_budget_reached"
        if len(self.templates) >= self.budgets.max_templates:
            return "template_budget_reached"
        if len(self.substates) >= self.budgets.max_substates:
            return "substate_budget_reached"
        return None

    def _pick_next_control(self, sub: BehavioralSubState) -> ControlNode | None:
        cands = [
            self.controls[cid]
            for cid in sub.control_ids
            if cid in self.controls
            and self.controls[cid].authorized
            and self.controls[cid].readiness_status == "actionable"
            and self.controls[cid].attempts == 0
            and self.controls[cid].canonical_key not in self.executed_canonical_keys
            and self.controls[cid].canonical_key not in self.failed_canonical_keys
        ]
        if not cands:
            return None

        unvisited_link_count = sum(
            1 for c in cands if c.href and normalize_route_pattern(c.href) not in self.visited_routes
        )

        def _score(c: ControlNode) -> tuple[int, int, int, int, int]:
            # 1. Resolve active blocking overlay first (safe dismiss/close or drawer nav)
            in_active_overlay = 1 if (sub.has_blocking_modal and c.region in ("dialog", "drawer")) else 0
            is_dismiss = 1 if (in_active_overlay and _DISMISS_LABEL_RE.search(c.label)) else 0
            # 2. On dense directory/index pages (>=5 unvisited links), defer standalone non-form filter inputs until links are explored
            is_standalone_filter = (
                unvisited_link_count >= 5
                and c.form_id is None
                and c.action_type == ActionType.FILL
                and bool(re.search(r"\b(filter|search)\b", c.label, re.I))
            )
            # 3. Continue active goal-oriented workflow within workflow_depth budget
            wf_advance = (
                1
                if (
                    not is_standalone_filter
                    and sub.workflow_depth < self.budgets.max_workflow_depth
                    and c.region not in ("footer", "sidebar")
                    and _WORKFLOW_ADVANCE_RE.search(c.label)
                )
                else 0
            )
            # 4. Unvisited internal links (bounded structural breadth)
            unvisited_link = (
                1
                if (
                    sub.structural_depth < self.budgets.max_structural_depth
                    and c.href
                    and normalize_route_pattern(c.href) not in self.visited_routes
                )
                else 0
            )
            # 5. Main content controls before chrome/footer
            non_chrome = 1 if (not is_standalone_filter and c.region not in ("header", "nav", "footer", "sidebar")) else 0
            return (in_active_overlay, is_dismiss, wf_advance, unvisited_link, non_chrome)

        cands.sort(key=_score, reverse=True)
        return cands[0]

    async def _emit_progress(
        self,
        session: BrowserSessionV5,
        message: str,
        t0: float,
        *,
        force_frame: bool = False,
    ) -> None:
        if self.progress_callback is None or session.page is None:
            return
        frame_bytes: bytes | None = None
        now = time.perf_counter()
        if force_frame or (now - self._last_frame_ts) >= 0.75:
            try:
                frame_bytes = await session.page.screenshot(type="jpeg", quality=62, timeout=2000)
                self._last_frame_ts = now
            except Exception:
                frame_bytes = None
        try:
            self.progress_callback(
                {
                    "stage": "phase1_modeling",
                    "message": message,
                    "current_url": session.page.url,
                    "actions_attempted": self.actions_attempted,
                    "max_actions": self.budgets.max_actions,
                    "templates": len(self.templates),
                    "substates": len(self.substates),
                    "controls": len(self.controls),
                    "routes_visited": len(self.visited_routes),
                    "routes_discovered": max(len(self.discovered_urls), len(self.visited_routes)),
                    "apis": len({(e.method, e.url_pattern) for e in self.all_exchanges}),
                    "elapsed_seconds": round(now - t0, 1),
                    "frame_jpeg": frame_bytes,
                }
            )
        except Exception:
            pass

    async def run(self) -> ApplicationModelV5:
        t0 = time.perf_counter()
        session = BrowserSessionV5(self.config.target_url, headless=self.config.headless)
        termination = "exhausted_frontier"

        try:
            await session.start()
            assert session.page is not None
            t_nav = time.perf_counter()
            session.begin_window()
            ok = await session.goto(self.config.target_url)
            init_exchanges, _, _ = await session.end_window(settle_ms=350)
            self.timing.navigation_seconds += time.perf_counter() - t_nav
            self.all_exchanges.extend(init_exchanges)

            if not ok:
                termination = "entry_navigation_failed"
            else:
                perc = await self._perceive(session)
                current_sub = self._register_perception(
                    perc,
                    status_bucket=api_status_bucket([e.status_code for e in init_exchanges]),
                    structural_depth=0,
                    workflow_depth=0,
                )
                self.clean_snapshots[current_sub.substate_id] = await session.capture_snapshot()
                await self._emit_progress(
                    session,
                    f"Loaded {current_sub.route_pattern} ({len(current_sub.control_ids)} controls discovered)",
                    t0,
                    force_frame=True,
                )
                escape_attempts = 0

                while True:
                    hit = self._budget_hit(t0)
                    if hit:
                        termination = hit
                        self.boundaries.append(
                            CoverageBoundary(kind="budget_cap", route_pattern=current_sub.route_pattern, detail=hit)
                        )
                        break

                    # 1. Atomic form completion first (only for forms that actually have inputs; 0-input forms are simple button clicks)
                    pending_forms = [
                        self.forms[fid]
                        for fid in current_sub.form_ids
                        if fid in self.forms
                        and not self.forms[fid].completed
                        and bool(self.forms[fid].input_control_ids)
                        and (not current_sub.has_blocking_modal or self.forms[fid].in_modal)
                    ]
                    if pending_forms:
                        form_lbl = pending_forms[0].title or pending_forms[0].form_id
                        current_sub = await self._complete_form_atomically(session, current_sub, pending_forms[0], t0)
                        await self._emit_progress(
                            session,
                            f"Completed form '{form_lbl[:40]}' -> {current_sub.route_pattern}",
                            t0,
                        )
                        if not current_sub.is_mutated_branch and current_sub.substate_id not in self.clean_snapshots:
                            self.clean_snapshots[current_sub.substate_id] = await session.capture_snapshot()
                        continue

                    # 2. Next highest-priority actionable control
                    nxt = self._pick_next_control(current_sub)
                    if nxt is not None:
                        escape_attempts = 0
                        ok_act, exchanges, cerrs, dialogs, dur_ms, fail_reason = await self._execute_control(session, nxt)
                        perc_after = await self._perceive(session)
                        s_bucket = api_status_bucket([e.status_code for e in exchanges])
                        is_mut = any(e.is_mutating for e in exchanges) or nxt.mutation_risk == MutationRisk.STATE_MUTATING
                        is_wf = bool(_WORKFLOW_ADVANCE_RE.search(nxt.label) or is_mut)
                        next_s_depth = (
                            current_sub.structural_depth + 1
                            if perc_after.route_pattern != current_sub.route_pattern and not is_wf
                            else current_sub.structural_depth
                        )
                        next_w_depth = current_sub.workflow_depth + 1 if is_wf else current_sub.workflow_depth
                        next_sub = self._register_perception(
                            perc_after,
                            status_bucket=s_bucket,
                            structural_depth=next_s_depth,
                            workflow_depth=next_w_depth,
                            is_mutated_branch=current_sub.is_mutated_branch or is_mut,
                        )
                        outcome = (
                            "blocked"
                            if (fail_reason and fail_reason.startswith("readiness:"))
                            else "failed"
                            if not ok_act
                            else "template_changed"
                            if next_sub.template_id != current_sub.template_id
                            else "substate_changed"
                            if next_sub.substate_id != current_sub.substate_id
                            else "same_state_effect"
                        )
                        self.transitions.append(
                            CausalTransition(
                                from_substate_id=current_sub.substate_id,
                                to_substate_id=next_sub.substate_id,
                                control_id=nxt.control_id,
                                control_label=nxt.label,
                                action_type=nxt.action_type,
                                api_exchanges=exchanges,
                                dialogs_observed=dialogs,
                                console_errors=cerrs,
                                dom_alerts_after=perc_after.alerts,
                                outcome=outcome,
                                failure_reason=fail_reason,
                                is_mutating=is_mut,
                                workflow_step=is_wf,
                                duration_ms=dur_ms,
                            )
                        )
                        current_sub = next_sub
                        await self._emit_progress(
                            session,
                            f"[{self.actions_attempted}/{self.budgets.max_actions}] {nxt.action_type.value} '{nxt.label[:38]}' -> {outcome} ({current_sub.route_pattern})",
                            t0,
                        )
                        if not current_sub.is_mutated_branch and current_sub.substate_id not in self.clean_snapshots:
                            self.clean_snapshots[current_sub.substate_id] = await session.capture_snapshot()
                        continue

                    # 2b. If stuck inside a blocking overlay (drawer/modal) with no remaining controls, dismiss via Escape
                    if current_sub.has_blocking_modal and escape_attempts < 2:
                        escape_attempts += 1
                        try:
                            await session.page.keyboard.press("Escape")
                            await session.page.wait_for_timeout(250)
                            perc_esc = await self._perceive(session)
                            current_sub = self._register_perception(
                                perc_esc,
                                structural_depth=current_sub.structural_depth,
                                workflow_depth=current_sub.workflow_depth,
                                is_mutated_branch=current_sub.is_mutated_branch,
                            )
                            continue
                        except Exception:
                            pass

                    # 3. Safe backtracking: navigate directly to next unvisited internal route (never replay mutating branches)
                    unvisited_rp = next((rp for rp in self.discovered_urls if rp not in self.visited_routes), None)
                    if unvisited_rp is not None:
                        if current_sub.is_mutated_branch:
                            t_rest = time.perf_counter()
                            self.boundaries.append(
                                CoverageBoundary(
                                    kind="mutating_replay_skip",
                                    route_pattern=current_sub.route_pattern,
                                    detail=f"Restoring clean session snapshot instead of replaying mutating branch before visiting {unvisited_rp}",
                                )
                            )
                            root_snap = next(iter(self.clean_snapshots.values()), None)
                            if root_snap:
                                await session.restore_snapshot(root_snap)
                            self.timing.restoration_seconds += time.perf_counter() - t_rest
                        t_nav2 = time.perf_counter()
                        session.begin_window()
                        nav_ok = await session.goto(self.discovered_urls[unvisited_rp])
                        nav_ex, _, _ = await session.end_window(settle_ms=280)
                        self.timing.navigation_seconds += time.perf_counter() - t_nav2
                        self.all_exchanges.extend(nav_ex)
                        if nav_ok:
                            perc_nav = await self._perceive(session)
                            current_sub = self._register_perception(
                                perc_nav,
                                status_bucket=api_status_bucket([e.status_code for e in nav_ex]),
                                structural_depth=1,
                                workflow_depth=0,
                                is_mutated_branch=False,
                            )
                            continue
                        self.visited_routes.add(unvisited_rp)
                        continue

                    break
        finally:
            await session.close()

        t_synth = time.perf_counter()
        duration_s = round(time.perf_counter() - t0, 2)
        self.timing.llm_seconds = round(self.llm.total_llm_seconds, 3) if self.llm else 0.0
        model = await synthesize_application_model(
            config=self.config,
            duration_s=duration_s,
            termination_reason=termination,
            auth_scope=self.auth_scope,  # type: ignore[arg-type]
            templates=list(self.templates.values()),
            substates=list(self.substates.values()),
            controls=list(self.controls.values()),
            forms=list(self.forms.values()),
            transitions=self.transitions,
            exchanges=self.all_exchanges,
            observed_rules=self.observed_rules,
            boundaries=self.boundaries,
            discovered_routes=set(self.discovered_urls.keys()) | self.visited_routes,
            visited_routes=self.visited_routes,
            actions_attempted=self.actions_attempted,
            actions_succeeded=self.actions_succeeded,
            actions_failed=self.actions_failed,
            actions_blocked=self.actions_blocked,
            timing=self.timing,
            llm=self.llm,
        )
        model.timing.synthesis_seconds = round(time.perf_counter() - t_synth, 3)
        model.timing.llm_seconds = round(self.llm.total_llm_seconds, 3) if self.llm else 0.0
        model.timing.perception_seconds = round(model.timing.perception_seconds, 3)
        model.timing.navigation_seconds = round(model.timing.navigation_seconds, 3)
        model.timing.interaction_seconds = round(model.timing.interaction_seconds, 3)
        model.timing.restoration_seconds = round(model.timing.restoration_seconds, 3)
        model.timing.total_seconds = round(time.perf_counter() - t0, 2)
        model.duration_seconds = model.timing.total_seconds
        return model
