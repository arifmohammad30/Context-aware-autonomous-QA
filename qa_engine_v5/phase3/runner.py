"""Phase 3 Batch 1: Deterministic Playwright Step Runner & Structured Runtime Observation Collector.

Executes actual Phase 2 Rev3 TestIntentV5 objects verbatim:
- Enforces pre-execution readiness, security authorization, origin sandboxing, and credential redaction.
- Resolves parameterized route patterns strictly from grounded Phase 1 evidence (PageTemplate /
  BehavioralSubState / CausalTransition BFS) — never inventing URLs or steps.
- Resolves LocatorSpecs across all 5 Phase 1 strategies (testid, id, aria, href, css) with
  visibility-first fallback and frame support.
- Executes all 11 TestStepV5 actions: navigate, dismiss_overlay, fill, select, check, click,
  submit, press_enter, reload, set_viewport, assert.
- Captures a multi-channel RuntimeObservationBundle (DOM, layout, a11y, item/price entries,
  validation/HTML5 validity, same-origin API exchanges, console/page errors, dialogs, budgets).
"""

from __future__ import annotations

import asyncio
from collections import deque
import re
import time
from typing import Any
from urllib.parse import urljoin

from playwright.async_api import Frame, Locator, Page

from ..browser import BrowserSessionV5, origin_of
from ..models import ApplicationModelV5, ControlNode, LocatorSpec
from ..perception import perceive_page
from ..phase2.models import TestIntentV5, TestStepV5
from ..state import compute_substate_id, compute_template_id, normalize_route_pattern
from .models import (
    ActionOutcomeStatus,
    BudgetAccountingV5,
    ExecutionFailureClass,
    Phase3ConfigV5,
    RuntimeDOMSnapshot,
    RuntimeObservationBundle,
    StepExecutionResult,
)

_DISMISS_LABEL_RE = re.compile(r"\b(close|dismiss|cancel|accept|got it|ok|no thanks|skip)\b", re.I)
_VIEWPORT_RE = re.compile(r"(\d{3,4})\s*[x×]\s*(\d{3,4})", re.I)
_PASSWORD_HINT_RE = re.compile(r"passw|pwd|secret|token", re.I)

# Single fast generalized JS probe for DOM validation, item/price extraction, layout overflow, focus/a11y, and XSS nodes.
_RUNTIME_PROBE_JS = r"""
() => {
  const isVisible = (el) => {
    if (!el || !(el instanceof Element)) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity || '1') === 0) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  };
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();

  // 1. HTML5 validation messages & invalid controls
  const invalidFields = [];
  const validationMsgs = [];
  document.querySelectorAll('input, textarea, select').forEach((el) => {
    if (!isVisible(el)) return;
    if (typeof el.checkValidity === 'function' && !el.checkValidity()) {
      const lbl = norm(el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('name') || el.id || el.tagName);
      invalidFields.push(lbl.slice(0, 60));
      if (el.validationMessage) validationMsgs.push(norm(el.validationMessage).slice(0, 140));
    }
  });

  // 2. Visible inline error / validation / alert containers
  document.querySelectorAll('[role="alert"], [aria-live="assertive"], [aria-live="polite"], .error, .alert, .invalid-feedback, .mat-error, .error-message-container, [data-test="error"]').forEach((el) => {
    if (!isVisible(el)) return;
    const t = norm(el.innerText || el.textContent);
    if (t && t.length <= 240) validationMsgs.push(t);
  });

  // 3. Disabled submit/action buttons
  const disabledSubmits = [];
  document.querySelectorAll('button, input[type="submit"], [role="button"]').forEach((el) => {
    if (!isVisible(el)) return;
    const dis = el.disabled || el.getAttribute('aria-disabled') === 'true';
    if (dis) {
      const lbl = norm(el.innerText || el.value || el.getAttribute('aria-label') || 'button');
      if (lbl) disabledSubmits.push(lbl.slice(0, 60));
    }
  });

  // 4. Non-password input values (for state/retention checks)
  const inputVals = {};
  document.querySelectorAll('input, textarea, select').forEach((el) => {
    if (!isVisible(el)) return;
    const itype = (el.getAttribute('type') || '').toLowerCase();
    if (itype === 'password' || itype === 'hidden') return;
    const lbl = norm(el.getAttribute('aria-label') || el.getAttribute('placeholder') || el.getAttribute('name') || el.id || el.tagName);
    if (lbl && Object.keys(inputVals).length < 25) {
      inputVals[lbl.slice(0, 50)] = String(el.value ?? '').slice(0, 80);
    }
  });

  // 5. Generalized catalog/cart/list item + price entries (for sort monotonicity & cross-route consistency)
  const itemEntries = [];
  const priceRe = /(?:[$€£¥₹]|USD|EUR|GBP)\s*\d+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})\s*(?:[$€£¥₹]|USD|EUR)/;
  const candidateContainers = document.querySelectorAll(
    'article, li, tr, [class*="item"], [class*="product"], [class*="card"], [class*="cart"], [class*="todo"], [class*="room"]'
  );
  const seenItemText = new Set();
  for (const el of candidateContainers) {
    if (itemEntries.length >= 25) break;
    if (!isVisible(el)) continue;
    const txt = norm(el.innerText || '');
    if (!txt || txt.length < 2 || txt.length > 360 || seenItemText.has(txt)) continue;
    const mPrice = txt.match(priceRe);
    const titleEl = el.querySelector('h1,h2,h3,h4,h5,a,[class*="name"],[class*="title"],label');
    const title = titleEl ? norm(titleEl.innerText || titleEl.textContent).slice(0, 100) : txt.slice(0, 80);
    if (mPrice || el.tagName === 'LI' || el.matches('[class*="item"],[class*="product"],[class*="todo"]')) {
      seenItemText.add(txt);
      itemEntries.push({
        title: title,
        price: mPrice ? mPrice[0] : '',
        text: txt.slice(0, 180)
      });
    }
  }

  // 6. Viewport & horizontal overflow
  const vw = window.innerWidth || document.documentElement.clientWidth || 0;
  const vh = window.innerHeight || document.documentElement.clientHeight || 0;
  const sw = Math.max(document.documentElement.scrollWidth || 0, document.body ? document.body.scrollWidth : 0);

  // 7. Accessibility: active/focused element + unlabeled interactive count
  const ae = document.activeElement;
  let focusTag = '';
  let focusName = '';
  let focusRing = false;
  if (ae && ae !== document.body && ae !== document.documentElement) {
    focusTag = (ae.tagName || '').toLowerCase();
    focusName = norm(ae.getAttribute('aria-label') || ae.innerText || ae.getAttribute('placeholder') || ae.getAttribute('title') || ae.id || '').slice(0, 80);
    const fs = window.getComputedStyle(ae);
    focusRing = (fs.outlineStyle !== 'none' && parseFloat(fs.outlineWidth || '0') > 0) || (fs.boxShadow && fs.boxShadow !== 'none');
  }
  let unlabeledCount = 0;
  document.querySelectorAll('button, a[href], input:not([type="hidden"]), select, textarea, [role="button"], [role="link"]').forEach((el) => {
    if (!isVisible(el)) return;
    const nm = norm(el.getAttribute('aria-label') || el.innerText || el.getAttribute('placeholder') || el.getAttribute('title') || el.getAttribute('alt') || '');
    if (!nm) unlabeledCount += 1;
  });

  // 8. Injected XSS marker check (benign probe nodes that must never become executable DOM nodes)
  let xssCount = 0;
  document.querySelectorAll('script').forEach((s) => {
    const t = (s.textContent || '') + (s.getAttribute('src') || '');
    if (/qa_probe|qa_xss|alert\s*\(/i.test(t)) xssCount += 1;
  });
  document.querySelectorAll('[onerror], [onload], [onclick]').forEach((el) => {
    const attrs = ['onerror', 'onload', 'onclick'].map((a) => el.getAttribute(a) || '').join(' ');
    if (/qa_probe|qa_xss|alert\s*\(/i.test(attrs)) xssCount += 1;
  });

  // 9. Visible body text excerpt
  const bodyText = norm(document.body ? document.body.innerText : '');

  return {
    invalid_form_fields: Array.from(new Set(invalidFields)).slice(0, 12),
    validation_messages: Array.from(new Set(validationMsgs)).slice(0, 10),
    disabled_submit_labels: Array.from(new Set(disabledSubmits)).slice(0, 8),
    input_values: inputVals,
    item_entries: itemEntries,
    viewport_width: vw,
    viewport_height: vh,
    scroll_width: sw,
    has_horizontal_overflow: vw > 0 && sw > vw + 4,
    focused_tag: focusTag,
    focused_accessible_name: focusName,
    focus_visible_ring: Boolean(focusRing),
    unlabeled_interactive_count: unlabeledCount,
    injected_xss_node_count: xssCount,
    visible_text_excerpt: bodyText.slice(0, 1200),
    visible_text_length: bodyText.length
  };
}
"""


def sanitize_input_value(
    value: str | None,
    control_label: str | None = None,
    input_type: str | None = None,
    auth_credentials: dict[str, str] | None = None,
) -> tuple[str | None, bool]:
    """Redact passwords and operator-supplied credentials from traces and logs."""
    if value is None:
        return None, False
    is_pwd = (input_type or "").lower() == "password" or bool(_PASSWORD_HINT_RE.search(control_label or ""))
    if is_pwd and value != "":
        return "***REDACTED***", True
    if auth_credentials:
        for k in ("password", "token", "secret"):
            sec = auth_credentials.get(k)
            if sec and sec in value:
                return "***REDACTED***", True
    return value, False


def _is_parameterized_route(route: str) -> bool:
    return "*" in route or "{" in route or "}" in route


def _route_pattern_matches(pattern: str, candidate_pattern: str) -> bool:
    if pattern == candidate_pattern:
        return True
    return pattern.rstrip("/") == candidate_pattern.rstrip("/")


def resolve_target_url(
    model: ApplicationModelV5,
    target_route: str | None,
    current_url: str | None = None,
) -> tuple[str | None, str, list[str]]:
    """Resolve a TestStepV5 target_route strictly from grounded Phase 1 evidence.

    Returns: (resolved_url_or_none, resolution_note, fallback_transition_control_ids)
    Never invents concrete IDs or ungrounded URLs.
    """
    if not target_route:
        return current_url or model.target_url, "kept_current_url", []

    if target_route.startswith(("http://", "https://")):
        if origin_of(target_route) != origin_of(model.target_url):
            return None, f"unauthorized_origin:{target_route}", []
        return target_route, "direct_authorized_url", []

    # 1. Exact or normalized match in Phase 1 PageTemplates (grounded representative_url)
    for tmpl in model.templates:
        if _route_pattern_matches(tmpl.route_pattern, target_route) and tmpl.representative_url:
            if not _is_parameterized_route(tmpl.representative_url):
                return tmpl.representative_url, f"grounded_template:{tmpl.template_id}", []

    # 2. Exact or normalized match in Phase 1 BehavioralSubStates
    for sub in model.substates:
        if _route_pattern_matches(sub.route_pattern, target_route) and sub.representative_url:
            if not _is_parameterized_route(sub.representative_url):
                return sub.representative_url, f"grounded_substate:{sub.substate_id}", []

    # 3. If parameterized and no concrete representative_url exists, find shortest grounded CausalTransition path
    if _is_parameterized_route(target_route):
        path = _find_grounded_transition_path(model, target_route)
        if path:
            return model.target_url, f"transition_path_len_{len(path)}", path
        return None, f"ungrounded_parameterized_route:{target_route}", []

    # 4. Concrete non-parameterized relative route: join with target_url origin
    if target_route.startswith("/#/"):
        base = origin_of(model.target_url) or model.target_url.rstrip("/")
        return f"{base}{target_route}", "joined_hash_route", []
    return urljoin(model.target_url, target_route), "joined_relative_route", []


def _find_grounded_transition_path(
    model: ApplicationModelV5,
    target_route: str,
    start_route: str | None = None,
) -> list[str]:
    """Shortest BFS path of Phase 1 control_ids reaching a substate matching target_route."""
    sub_by_id = {s.substate_id: s for s in model.substates}
    adj: dict[str, list[tuple[str, str]]] = {}
    for tr in model.transitions:
        adj.setdefault(tr.from_substate_id, []).append((tr.control_id, tr.to_substate_id))

    start_ids: list[str] = []
    if start_route:
        start_ids = [s.substate_id for s in model.substates if _route_pattern_matches(s.route_pattern, start_route)]
    if not start_ids:
        start_ids = [s.substate_id for s in model.substates if s.depth == 0]
    if not start_ids and model.substates:
        start_ids = [model.substates[0].substate_id]

    q: deque[tuple[str, list[str]]] = deque((sid, []) for sid in start_ids)
    seen = set(start_ids)
    while q:
        sid, path = q.popleft()
        if len(path) >= 6:
            continue
        for cid, nxt in adj.get(sid, []):
            nxt_path = [*path, cid]
            nxt_sub = sub_by_id.get(nxt)
            if nxt_sub and _route_pattern_matches(nxt_sub.route_pattern, target_route):
                return nxt_path
            if nxt not in seen:
                seen.add(nxt)
                q.append((nxt, nxt_path))
    return []


def _locator_priority_key(spec: LocatorSpec) -> int:
    order = {"testid": 0, "id": 1, "aria": 2, "href": 3, "css": 4}
    return order.get(spec.strategy, 9)


def _find_target_frame(page: Page, frame_url: str | None) -> Page | Frame:
    if not frame_url:
        return page
    for fr in page.frames:
        if fr.url and frame_url in fr.url:
            return fr
    return page


async def resolve_locator_specs(
    page: Page,
    locators: list[LocatorSpec],
    control_label: str | None = None,
    require_visible: bool = True,
) -> tuple[Locator | None, str | None, str | None]:
    """Resolve LocatorSpec list in priority order (testid -> id -> aria -> href -> css).

    Returns (locator, strategy_used, value_used).
    """
    ordered = sorted(locators, key=_locator_priority_key)
    # Pass 1: prefer visible element; Pass 2 (if not require_visible): allow attached
    passes = [True, False] if not require_visible else [True]
    for want_vis in passes:
        for spec in ordered:
            root = _find_target_frame(page, spec.frame_url)
            try:
                if spec.strategy == "testid":
                    esc = spec.value.replace('"', '\\"')
                    loc = root.locator(f'[data-testid="{esc}"], [data-test="{esc}"], [data-qa="{esc}"]').first
                elif spec.strategy == "id":
                    esc = spec.value.replace('"', '\\"')
                    loc = root.locator(f'[id="{esc}"]').first
                elif spec.strategy == "aria" and spec.role and spec.name:
                    loc = root.get_by_role(spec.role, name=re.compile(rf"^{re.escape(spec.name)}$", re.I)).first  # type: ignore[arg-type]
                    if await loc.count() == 0:
                        loc = root.get_by_role(spec.role, name=re.compile(re.escape(spec.name), re.I)).first  # type: ignore[arg-type]
                elif spec.strategy == "href":
                    esc = spec.value.replace('"', '\\"')
                    loc = root.locator(f'a[href="{esc}"]').first
                else:
                    loc = root.locator(spec.value).first

                if await loc.count() > 0:
                    if not want_vis:
                        return loc, spec.strategy, spec.value
                    try:
                        if await loc.is_visible():
                            return loc, spec.strategy, spec.value
                    except Exception:
                        continue
            except Exception:
                continue

    # Last-resort accessible-name fallback ONLY when control_label is grounded from Phase 1/2
    if control_label:
        try:
            loc = page.get_by_label(re.compile(re.escape(control_label), re.I)).first
            if await loc.count() > 0 and (not require_visible or await loc.is_visible()):
                return loc, "label_fallback", control_label
        except Exception:
            pass
    return None, None, None


class Phase3StepRunnerV5:
    """Deterministic Playwright executor for Phase 2 Rev3 TestIntentV5 scenarios."""

    def __init__(self, model: ApplicationModelV5, config: Phase3ConfigV5 | None = None) -> None:
        self.model = model
        self.config = config or Phase3ConfigV5()
        self._controls_by_id: dict[str, ControlNode] = {c.control_id: c for c in model.controls}
        self._known_routes: set[str] = {t.route_pattern for t in model.templates}
        self._known_apis: set[tuple[str, str]] = {(ep.method, ep.endpoint_pattern) for ep in model.api_endpoints}
        self._auth_snapshot: dict[str, Any] | None = None

    async def capture_dom_snapshot(self, session: BrowserSessionV5) -> RuntimeDOMSnapshot:
        assert session.page is not None
        page = session.page
        perc = await perceive_page(page, session.allowed_origin, max_repeat_samples=2)
        probe: dict[str, Any] = {}
        try:
            probe = await page.evaluate(_RUNTIME_PROBE_JS)
        except Exception:
            probe = {}

        norm_route = normalize_route_pattern(perc.url)
        tmpl_id = compute_template_id(norm_route, perc.landmark_signature, perc.auth_state)
        sub_id = compute_substate_id(
            tmpl_id,
            perc.active_modal_title,
            perc.selected_tabs,
            perc.alerts,
            "none",
            perc.active_overlay_kind,
        )
        has_login = any(c.input_type == "password" for c in perc.controls)
        has_logout = any(re.search(r"\b(log\s*out|sign\s*out)\b", c.label, re.I) for c in perc.controls)

        return RuntimeDOMSnapshot(
            url=perc.url,
            normalized_route=norm_route,
            template_id=tmpl_id,
            substate_id=sub_id,
            title=perc.title,
            primary_heading=perc.primary_heading,
            headings=list(perc.headings[:8]),
            visible_text_excerpt=str(probe.get("visible_text_excerpt", "")),
            visible_text_length=int(probe.get("visible_text_length", 0)),
            alert_messages=list(perc.alerts[:8]),
            validation_messages=list(probe.get("validation_messages", []))[:10],
            invalid_form_fields=list(probe.get("invalid_form_fields", []))[:12],
            disabled_submit_labels=list(probe.get("disabled_submit_labels", []))[:8],
            has_login_form=has_login,
            has_logout_control=has_logout,
            active_overlay_kind=perc.active_overlay_kind,
            has_blocking_modal=perc.has_blocking_modal,
            interactive_control_count=len(perc.controls),
            input_values=dict(probe.get("input_values", {})),
            item_entries=list(probe.get("item_entries", []))[:25],
            viewport_width=int(probe.get("viewport_width", 1366)),
            viewport_height=int(probe.get("viewport_height", 840)),
            scroll_width=int(probe.get("scroll_width", 1366)),
            has_horizontal_overflow=bool(probe.get("has_horizontal_overflow", False)),
            focused_tag=str(probe.get("focused_tag", "")),
            focused_accessible_name=str(probe.get("focused_accessible_name", "")),
            focus_visible_ring=bool(probe.get("focus_visible_ring", False)),
            unlabeled_interactive_count=int(probe.get("unlabeled_interactive_count", 0)),
            injected_xss_node_count=int(probe.get("injected_xss_node_count", 0)),
        )

    async def _dismiss_blocking_overlays(
        self,
        session: BrowserSessionV5,
        logs: list[str],
        budget: BudgetAccountingV5,
    ) -> bool:
        """Generalized overlay dismissal using Phase 1's perceive_page() readiness semantics."""
        assert session.page is not None
        dismissed_any = False
        for _ in range(2):
            perc = await perceive_page(session.page, session.allowed_origin, max_repeat_samples=2)
            if not perc.has_blocking_modal and perc.active_overlay_kind not in ("modal", "cookie_banner", "drawer"):
                break
            close_ctrls = [
                c for c in perc.controls
                if c.region in ("dialog", "drawer", "menu")
                and c.readiness_status == "actionable"
                and _DISMISS_LABEL_RE.search(c.label or "")
            ]
            if not close_ctrls:
                close_ctrls = [
                    c for c in perc.controls
                    if c.readiness_status == "actionable"
                    and re.search(r"\b(dismiss|close welcome|accept all|got it|me want it)\b", c.label or "", re.I)
                ]
            clicked = False
            for cc in close_ctrls[:2]:
                loc, strat, _ = await resolve_locator_specs(session.page, cc.locators, cc.label, require_visible=True)
                if loc is not None:
                    try:
                        await loc.click(timeout=2500)
                        budget.browser_actions_executed += 1
                        await asyncio.sleep(0.25)
                        logs.append(f"Dismissed overlay via '{cc.label}' ({strat})")
                        dismissed_any = True
                        clicked = True
                        break
                    except Exception:
                        continue
            if not clicked:
                try:
                    await session.page.keyboard.press("Escape")
                    await asyncio.sleep(0.2)
                    logs.append("Sent Escape to clear overlay")
                    dismissed_any = True
                except Exception:
                    break
        return dismissed_any

    async def _bootstrap_authenticated_session(
        self,
        session: BrowserSessionV5,
        logs: list[str],
        budget: BudgetAccountingV5,
    ) -> bool:
        """Authenticate once using grounded Phase 1 login form + operator credentials, caching storage_state."""
        creds = self.config.auth_credentials
        if not creds or not (creds.get("username") and creds.get("password")):
            logs.append("Missing operator credentials for authenticated_session precondition")
            return False

        if self._auth_snapshot is not None:
            ok = await session.restore_snapshot(self._auth_snapshot)
            if ok and session.page is not None:
                budget.navigations_executed += 1
                chk = await perceive_page(session.page, session.allowed_origin, max_repeat_samples=2)
                if chk.controls and not any(c.input_type == "password" for c in chk.controls):
                    logs.append("Restored cached authenticated storage_state snapshot")
                    return True
                logs.append("Cached storage_state snapshot landed on empty/login view (CSR SPA); re-authenticating via grounded login form")
                await session._new_context(storage_state=None)

        # Locate grounded login route from Phase 1 model (form containing a password control)
        login_url = self.model.target_url
        login_form = None
        for frm in self.model.forms:
            inps = [self._controls_by_id.get(cid) for cid in frm.input_control_ids]
            if any(c and c.input_type == "password" for c in inps):
                login_form = frm
                resolved, _, _ = resolve_target_url(self.model, frm.route_pattern)
                if resolved:
                    login_url = resolved
                break

        ok_nav = await session.goto(login_url, timeout_ms=self.config.navigation_timeout_ms)
        budget.navigations_executed += 1
        if not ok_nav or session.page is None:
            logs.append(f"Auth bootstrap navigation failed: {login_url}")
            return False

        await self._dismiss_blocking_overlays(session, logs, budget)
        perc = await perceive_page(session.page, session.allowed_origin, max_repeat_samples=2)

        user_ctrl = None
        pass_ctrl = None
        submit_ctrl = None
        if login_form is not None:
            for cid in login_form.input_control_ids:
                c = self._controls_by_id.get(cid)
                if not c:
                    continue
                if c.input_type == "password":
                    pass_ctrl = c
                elif user_ctrl is None and c.input_type in ("text", "email", None):
                    user_ctrl = c
            for cid in login_form.submit_control_ids:
                c = self._controls_by_id.get(cid)
                if c:
                    submit_ctrl = c
                    break

        # Fallback to live perceived password/user/submit controls on login page
        if pass_ctrl is None:
            pass_ctrl = next((c for c in perc.controls if c.input_type == "password"), None)
        if user_ctrl is None:
            user_ctrl = next(
                (
                    c for c in perc.controls
                    if c.input_type in ("email", "text")
                    and re.search(r"user|email|login|account", c.label, re.I)
                ),
                None,
            )
        if submit_ctrl is None:
            submit_ctrl = next(
                (
                    c for c in perc.controls
                    if c.tag in ("button", "input")
                    and re.search(r"log\s*in|sign\s*in|submit", c.label, re.I)
                ),
                None,
            )

        if not (user_ctrl and pass_ctrl and submit_ctrl):
            logs.append("Auth bootstrap could not identify grounded username/password/submit controls")
            return False

        u_loc, _, _ = await resolve_locator_specs(session.page, user_ctrl.locators, user_ctrl.label)
        p_loc, _, _ = await resolve_locator_specs(session.page, pass_ctrl.locators, pass_ctrl.label)
        s_loc, _, _ = await resolve_locator_specs(session.page, submit_ctrl.locators, submit_ctrl.label)
        if not (u_loc and p_loc and s_loc):
            logs.append("Auth bootstrap locator resolution failed on live login page")
            return False

        try:
            await u_loc.fill(creds["username"], timeout=self.config.step_timeout_ms)
            await p_loc.fill(creds["password"], timeout=self.config.step_timeout_ms)
            await s_loc.click(timeout=self.config.step_timeout_ms)
            budget.browser_actions_executed += 3
            await asyncio.sleep(0.6)
            try:
                await session.page.wait_for_load_state("networkidle", timeout=2500)
            except Exception:
                pass
        except Exception as exc:
            logs.append(f"Auth bootstrap interaction failed: {str(exc)[:120]}")
            return False

        # Verify login actually succeeded (no longer on login form or logout/authenticated route visible)
        after_perc = await perceive_page(session.page, session.allowed_origin, max_repeat_samples=2)
        still_login = any(c.input_type == "password" for c in after_perc.controls) and normalize_route_pattern(after_perc.url) == normalize_route_pattern(login_url)
        if still_login:
            logs.append("Auth bootstrap submitted credentials but remained on login form")
            return False

        self._auth_snapshot = await session.capture_snapshot()
        logs.append(f"Authenticated session established and cached (landed on {normalize_route_pattern(after_perc.url)})")
        return True

    async def _execute_single_step(
        self,
        session: BrowserSessionV5,
        step: TestStepV5,
        budget: BudgetAccountingV5,
        is_async_intent: bool = False,
    ) -> tuple[StepExecutionResult, list[Any], list[str], list[str], bool]:
        assert session.page is not None
        page = session.page
        t0 = time.perf_counter()
        route_before = normalize_route_pattern(page.url) if page.url and page.url != "about:blank" else ""

        ctrl_meta = self._controls_by_id.get(step.control_id or "")
        input_type = ctrl_meta.input_type if ctrl_meta else None
        sanitized_val, was_redacted = sanitize_input_value(
            step.input_value,
            control_label=step.control_label,
            input_type=input_type,
            auth_credentials=self.config.auth_credentials,
        )

        # Resolve locator list: step.locators first, supplemented by grounded Phase 1 ControlNode.locators
        loc_specs: list[LocatorSpec] = list(step.locators or [])
        if not loc_specs and ctrl_meta is not None:
            loc_specs = list(ctrl_meta.locators)

        session.begin_window()
        status: ActionOutcomeStatus = "succeeded"
        failure_class: ExecutionFailureClass = "none"
        resolved_url: str | None = None
        strat_used: str | None = None
        val_used: str | None = None
        disabled_obs = False
        err_msg = ""
        recovery_probe_errs: list[str] = []

        try:
            if step.action == "navigate":
                url, res_note, trans_path = resolve_target_url(self.model, step.target_route, current_url=page.url)
                if url is None:
                    status = "failed"
                    failure_class = "plan_invalid_or_ungrounded" if "ungrounded" in res_note else "policy_blocked"
                    err_msg = f"Cannot resolve target route '{step.target_route}': {res_note}"
                else:
                    resolved_url = url
                    nav_status_code: int | None = None
                    try:
                        resp = await page.goto(url, wait_until="domcontentloaded", timeout=self.config.navigation_timeout_ms)
                        nav_status_code = resp.status if resp is not None else None
                        try:
                            await page.wait_for_load_state("networkidle", timeout=2500)
                        except Exception:
                            pass
                        ok_nav = True
                    except Exception:
                        ok_nav = False
                    budget.navigations_executed += 1

                    # Generalized CSR SPA deep-link recovery: if direct GET returns HTTP 404/4xx,
                    # recover to the grounded base/authenticated shell and replay Phase 1's CausalTransition BFS path.
                    if ok_nav and nav_status_code is not None and nav_status_code >= 400 and step.target_route:
                        base_url = (
                            str(self._auth_snapshot["url"])
                            if (self._auth_snapshot and route_before and route_before != "/")
                            else self.model.target_url
                        )
                        base_route = normalize_route_pattern(base_url)
                        spa_path = _find_grounded_transition_path(self.model, step.target_route, start_route=base_route)
                        if not spa_path and base_route != "/":
                            spa_path = _find_grounded_transition_path(self.model, step.target_route, start_route="/")
                            base_url = self.model.target_url
                        if spa_path:
                            # Preserve direct-probe 404 console errors separately so they do not contaminate test-action telemetry
                            _, probe_c_errs, _ = await session.end_window(settle_ms=50)
                            recovery_probe_errs.extend(probe_c_errs)
                            if self._auth_snapshot and base_url == str(self._auth_snapshot.get("url")):
                                ok_nav = await self._bootstrap_authenticated_session(session, [], budget)
                                page = session.page  # type: ignore[assignment]
                            else:
                                ok_nav = await session.goto(base_url, timeout_ms=self.config.navigation_timeout_ms)
                                budget.navigations_executed += 1
                            session.begin_window()
                            trans_path = spa_path
                        else:
                            ok_nav = False
                            err_msg = f"HTTP {nav_status_code} on direct navigation to {url} (no grounded SPA transition path)"

                    if not ok_nav:
                        status = "failed"
                        failure_class = "navigation_failed"
                        if not err_msg:
                            err_msg = f"Navigation failed for {url}"
                    elif trans_path:
                        # Replay grounded Phase 1 transition path to reach parameterized or CSR SPA route
                        for cid in trans_path:
                            tc = self._controls_by_id.get(cid)
                            if tc is None:
                                status = "failed"
                                failure_class = "plan_invalid_or_ungrounded"
                                err_msg = f"Transition control {cid} missing from Phase 1 model"
                                break
                            tloc, _, _ = await resolve_locator_specs(page, tc.locators, tc.label)
                            if tloc is None:
                                status = "failed"
                                failure_class = "locator_not_found"
                                err_msg = f"Transition control '{tc.label}' not found while reaching {step.target_route}"
                                break
                            await tloc.click(timeout=self.config.step_timeout_ms)
                            budget.browser_actions_executed += 1
                            await asyncio.sleep(0.35)
                        if status == "succeeded" and page is not None:
                            resolved_url = page.url

            elif step.action == "dismiss_overlay":
                tmp_logs: list[str] = []
                await self._dismiss_blocking_overlays(session, tmp_logs, budget)

            elif step.action == "reload":
                await page.reload(wait_until="domcontentloaded", timeout=self.config.navigation_timeout_ms)
                try:
                    await page.wait_for_load_state("networkidle", timeout=2000)
                except Exception:
                    pass
                budget.navigations_executed += 1

            elif step.action == "set_viewport":
                m = _VIEWPORT_RE.search(f"{step.input_value or ''} {step.note or ''}")
                w, h = (int(m.group(1)), int(m.group(2))) if m else (375, 812)
                await page.set_viewport_size({"width": w, "height": h})
                await asyncio.sleep(0.2)
                budget.browser_actions_executed += 1

            elif step.action == "assert":
                # Observation/focus check step (e.g. accessibility focus/name invariant)
                if loc_specs:
                    loc, strat_used, val_used = await resolve_locator_specs(page, loc_specs, step.control_label)
                    if loc is None:
                        status = "failed"
                        failure_class = "locator_not_found"
                        err_msg = f"Assert target '{step.control_label}' not found on page"
                    else:
                        try:
                            await loc.scroll_into_view_if_needed(timeout=2000)
                            await loc.focus(timeout=2000)
                            budget.browser_actions_executed += 1
                        except Exception:
                            # Element may be visible/readable even if not focusable; capture state honestly
                            pass

            elif step.action in ("fill", "select", "check", "click", "submit", "press_enter"):
                if not loc_specs and not step.control_label:
                    status = "failed"
                    failure_class = "plan_invalid_or_ungrounded"
                    err_msg = f"Step {step.step_index} ({step.action}) has no locators or control_label"
                else:
                    loc, strat_used, val_used = await resolve_locator_specs(page, loc_specs, step.control_label)
                    if loc is None:
                        status = "failed"
                        failure_class = "locator_not_found"
                        err_msg = f"Could not resolve locator for '{step.control_label or step.control_id}' ({step.action})"
                    else:
                        try:
                            is_dis = await loc.is_disabled(timeout=1000)
                        except Exception:
                            is_dis = False

                        if is_dis and step.action in ("click", "submit"):
                            status = "disabled_control"
                            disabled_obs = True
                        else:
                            await loc.scroll_into_view_if_needed(timeout=2500)
                            if step.action == "fill":
                                val = "" if step.input_value is None else str(step.input_value)
                                await loc.fill(val, timeout=self.config.step_timeout_ms)
                                budget.browser_actions_executed += 1
                            elif step.action == "select":
                                val = "" if step.input_value is None else str(step.input_value)
                                try:
                                    await loc.select_option(label=val, timeout=self.config.step_timeout_ms)
                                except Exception:
                                    try:
                                        await loc.select_option(value=val, timeout=self.config.step_timeout_ms)
                                    except Exception:
                                        await loc.select_option(index=1, timeout=self.config.step_timeout_ms)
                                budget.browser_actions_executed += 1
                            elif step.action == "check":
                                await loc.check(timeout=self.config.step_timeout_ms)
                                budget.browser_actions_executed += 1
                            elif step.action == "press_enter":
                                await loc.press("Enter", timeout=self.config.step_timeout_ms)
                                budget.browser_actions_executed += 1
                            elif step.action in ("click", "submit"):
                                await loc.click(timeout=self.config.step_timeout_ms)
                                budget.browser_actions_executed += 1
            else:
                status = "failed"
                failure_class = "plan_invalid_or_ungrounded"
                err_msg = f"Unsupported TestStepV5 action: {step.action}"

        except Exception as exc:
            status = "failed"
            msg = str(exc)
            if any(k in msg.lower() for k in ("timeout", "intercept", "obscured", "not receive pointer")):
                failure_class = "action_timeout_or_intercepted"
            else:
                failure_class = "browser_exception"
            err_msg = msg[:220]

        if is_async_intent and step.action in ("click", "submit", "press_enter"):
            await self._wait_for_quiescence(page, max_wait_ms=self.config.async_settle_ms)
            exchanges, console_errs, dialogs = await session.end_window(settle_ms=100)
        elif step.action == "submit":
            await self._wait_for_quiescence(page, max_wait_ms=min(1400, self.config.async_settle_ms))
            exchanges, console_errs, dialogs = await session.end_window(settle_ms=150)
        else:
            exchanges, console_errs, dialogs = await session.end_window(settle_ms=self.config.settle_ms)
        route_after = normalize_route_pattern(page.url) if page.url and page.url != "about:blank" else ""
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        step_res = StepExecutionResult(
            step_index=step.step_index,
            action=step.action,
            target_route=step.target_route,
            control_id=step.control_id,
            control_label=step.control_label,
            status=status,
            failure_class=failure_class,
            resolved_url=resolved_url,
            resolved_locator_strategy=strat_used,
            resolved_locator_value=val_used,
            input_value_sanitized=sanitized_val,
            disabled_control_observed=disabled_obs,
            error_message=err_msg,
            timing_ms=elapsed_ms,
            route_before=route_before,
            route_after=route_after,
            api_exchanges_count=len(exchanges),
            new_console_errors_count=len(console_errs),
            dialogs_observed=list(dialogs[:4]),
            note=step.note,
        )
        return step_res, exchanges, console_errs, dialogs, was_redacted, recovery_probe_errs

    async def _wait_for_quiescence(self, page: Page, max_wait_ms: int = 2500) -> None:
        """Adaptive bounded quiescence polling: exits early once DOM text & interactive counts stabilize."""
        deadline = time.perf_counter() + max(200, max_wait_ms) / 1000.0
        prev_sig: tuple[int, int] | None = None
        stable_ticks = 0
        while time.perf_counter() < deadline:
            await asyncio.sleep(0.2)
            try:
                cur = await page.evaluate(
                    "() => [(document.body ? document.body.innerText.length : 0), document.querySelectorAll('a,button,input,select,textarea,[role=\"alert\"]').length]"
                )
                sig = (int(cur[0]), int(cur[1]))
            except Exception:
                break
            if prev_sig is not None and sig == prev_sig:
                stable_ticks += 1
                if stable_ticks >= 2:
                    break
            else:
                stable_ticks = 0
            prev_sig = sig

    async def execute_intent_in_session(
        self,
        session: BrowserSessionV5,
        intent: TestIntentV5,
        is_confirmation_replay: bool = False,
    ) -> RuntimeObservationBundle:
        """Execute a single Phase 2 TestIntentV5 verbatim inside an active BrowserSessionV5."""
        t_start = time.perf_counter()
        budget = BudgetAccountingV5(
            execution_attempts=1,
            confirmation_replays=1 if is_confirmation_replay else 0,
        )
        prereq_logs: list[str] = []

        # 1. Pre-execution policy & readiness gate (Principle 2 & 8)
        if intent.security_authorization == "requires_explicit_authorization" and not self.config.allow_active_security:
            budget.total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            return RuntimeObservationBundle(
                intent_id=intent.intent_id,
                intent_title=intent.title,
                testing_category=intent.testing_category.value,
                target_route=intent.target_route,
                runner_status="blocked",
                failure_class="policy_blocked",
                failure_reason="Security intent requires explicit operator authorization (--allow-active-security).",
                prerequisite_logs=["Blocked by security_authorization policy gate"],
                budget=budget,
            )

        if intent.pre_execution_readiness == "blocked_by_policy":
            budget.total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            return RuntimeObservationBundle(
                intent_id=intent.intent_id,
                intent_title=intent.title,
                testing_category=intent.testing_category.value,
                target_route=intent.target_route,
                runner_status="blocked",
                failure_class="policy_blocked",
                failure_reason=f"Blocked by pre_execution_readiness: {intent.feasibility_reason}",
                prerequisite_logs=["Blocked by pre_execution_readiness"],
                budget=budget,
            )

        if not intent.steps:
            budget.total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            return RuntimeObservationBundle(
                intent_id=intent.intent_id,
                intent_title=intent.title,
                testing_category=intent.testing_category.value,
                target_route=intent.target_route,
                runner_status="plan_invalid",
                failure_class="plan_invalid_or_ungrounded",
                failure_reason="TestIntentV5 contains zero executable steps.",
                budget=budget,
            )

        needs_auth = "authenticated_session" in intent.preconditions or intent.pre_execution_readiness == "requires_credentials"
        is_neg_auth = intent.testing_category.value == "authentication" and any(
            o.check_kind in ("auth_rejection", "validation_or_auth_rejection") for o in intent.oracles
        )

        # 2. Setup clean browser context & prerequisites
        t_setup = time.perf_counter()
        auth_used: Any = "anonymous"
        if needs_auth and not is_neg_auth:
            if not self.config.auth_credentials:
                budget.setup_ms = round((time.perf_counter() - t_setup) * 1000.0, 2)
                budget.total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
                return RuntimeObservationBundle(
                    intent_id=intent.intent_id,
                    intent_title=intent.title,
                    testing_category=intent.testing_category.value,
                    target_route=intent.target_route,
                    runner_status="blocked",
                    failure_class="missing_prerequisite",
                    failure_reason="Intent requires authenticated_session but no operator credentials were provided.",
                    prerequisite_logs=["Skipped: missing operator credentials for authenticated_session"],
                    budget=budget,
                )
            await session._new_context(storage_state=None)
            ok_auth = await self._bootstrap_authenticated_session(session, prereq_logs, budget)
            if not ok_auth:
                budget.setup_ms = round((time.perf_counter() - t_setup) * 1000.0, 2)
                budget.total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
                return RuntimeObservationBundle(
                    intent_id=intent.intent_id,
                    intent_title=intent.title,
                    testing_category=intent.testing_category.value,
                    target_route=intent.target_route,
                    runner_status="setup_failed",
                    failure_class="missing_prerequisite",
                    failure_reason="Failed to establish authenticated_session prerequisite.",
                    prerequisite_logs=prereq_logs,
                    budget=budget,
                )
            auth_used = "authenticated_session"
        else:
            # Always start fresh anonymous context so prior tests never leak cookies/DOM state
            await session._new_context(storage_state=None)
            auth_used = "anonymous"

        # If first step is NOT navigate, navigate to resolved target_route first
        ordered_steps = sorted(intent.steps, key=lambda s: s.step_index)
        if ordered_steps[0].action != "navigate":
            url, res_note, _ = resolve_target_url(self.model, intent.target_route)
            if url is None:
                budget.setup_ms = round((time.perf_counter() - t_setup) * 1000.0, 2)
                budget.total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
                return RuntimeObservationBundle(
                    intent_id=intent.intent_id,
                    intent_title=intent.title,
                    testing_category=intent.testing_category.value,
                    target_route=intent.target_route,
                    runner_status="plan_invalid",
                    failure_class="plan_invalid_or_ungrounded",
                    failure_reason=f"Cannot resolve initial target_route '{intent.target_route}': {res_note}",
                    prerequisite_logs=prereq_logs,
                    auth_context_used=auth_used,
                    budget=budget,
                )
            await session.goto(url, timeout_ms=self.config.navigation_timeout_ms)
            budget.navigations_executed += 1
            prereq_logs.append(f"Initial navigation to {url}")

        budget.setup_ms = round((time.perf_counter() - t_setup) * 1000.0, 2)

        # 3. Execute steps sequentially and collect multi-channel observations
        is_async_intent = intent.testing_category.value == "asynchronous" or any(
            o.check_kind in ("async_ui_settle", "api_ui_sync_after_async") for o in intent.oracles
        )
        need_overlay_dismiss = any("overlay" in p.lower() or "modal" in p.lower() for p in intent.preconditions)

        step_results: list[StepExecutionResult] = []
        all_exchanges = []
        all_console: list[str] = []
        all_page_errors: list[str] = []
        all_recovery_probe_errors: list[str] = []
        all_dialogs: list[str] = []
        intermediate_snaps: list[RuntimeDOMSnapshot] = []
        before_snap: RuntimeDOMSnapshot | None = None
        after_snap: RuntimeDOMSnapshot | None = None
        any_redacted = False
        any_disabled_submit = False
        runner_status: Any = "completed"
        failure_class: ExecutionFailureClass = "none"
        failure_reason = ""

        t_steps = time.perf_counter()
        obs_accum_s = 0.0

        for idx, step in enumerate(ordered_steps):
            # After initial navigate, dismiss blocking overlays if precondition or live modal requires it,
            # and capture before_snapshot before interactive steps begin!
            if idx == 1 and ordered_steps[0].action == "navigate" and session.page is not None:
                if need_overlay_dismiss or step.action != "dismiss_overlay":
                    await self._dismiss_blocking_overlays(session, prereq_logs, budget)
                t_obs = time.perf_counter()
                before_snap = await self.capture_dom_snapshot(session)
                obs_accum_s += time.perf_counter() - t_obs
            elif idx == 0 and step.action != "navigate" and session.page is not None:
                if need_overlay_dismiss:
                    await self._dismiss_blocking_overlays(session, prereq_logs, budget)
                t_obs = time.perf_counter()
                before_snap = await self.capture_dom_snapshot(session)
                obs_accum_s += time.perf_counter() - t_obs

            s_res, exchanges, console_errs, dialogs, redacted, probe_errs = await self._execute_single_step(
                session, step, budget, is_async_intent=is_async_intent
            )
            step_results.append(s_res)
            all_exchanges.extend(exchanges)
            all_recovery_probe_errors.extend(probe_errs)
            for ce in console_errs:
                if ce.startswith("pageerror:"):
                    all_page_errors.append(ce)
                else:
                    all_console.append(ce)
            all_dialogs.extend(dialogs)
            if redacted:
                any_redacted = True
            if s_res.disabled_control_observed:
                any_disabled_submit = True

            # Capture intermediate snapshot on multi-route steps (e.g. cross_route_item_price_consistency)
            if step.action == "navigate" and idx > 0 and session.page is not None:
                t_obs = time.perf_counter()
                intermediate_snaps.append(await self.capture_dom_snapshot(session))
                obs_accum_s += time.perf_counter() - t_obs

            if s_res.status == "failed":
                runner_status = "plan_invalid" if s_res.failure_class == "plan_invalid_or_ungrounded" else "step_failed"
                failure_class = s_res.failure_class
                failure_reason = f"Step {step.step_index} ({step.action}) failed: {s_res.error_message}"
                break

        budget.steps_ms = round((time.perf_counter() - t_steps - obs_accum_s) * 1000.0, 2)

        # Capture after_snapshot (and before_snapshot if single-step navigate/reload)
        if session.page is not None and session.page.url != "about:blank":
            t_obs = time.perf_counter()
            after_snap = await self.capture_dom_snapshot(session)
            if before_snap is None:
                before_snap = after_snap
            obs_accum_s += time.perf_counter() - t_obs

        budget.observation_ms = round(obs_accum_s * 1000.0, 2)
        budget.total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)

        # Summarize HTTP 4xx/5xx, mutations, and newly discovered routes/APIs vs frozen Phase 1
        http_5xx = [f"{ex.method} {ex.endpoint_pattern} ({ex.status_code})" for ex in all_exchanges if ex.status_code >= 500]
        http_4xx = [f"{ex.method} {ex.endpoint_pattern} ({ex.status_code})" for ex in all_exchanges if 400 <= ex.status_code < 500]
        server_mutated = any(
            ex.is_mutating
            and 200 <= ex.status_code < 300
            and not (ex.method == "POST" and "graphql" in ex.endpoint_pattern.lower() and not ex.request_schema.get("mutation"))
            for ex in all_exchanges
        )
        dom_mutated = bool(
            before_snap is not None
            and after_snap is not None
            and (
                before_snap.normalized_route != after_snap.normalized_route
                or before_snap.visible_text_length != after_snap.visible_text_length
                or before_snap.input_values != after_snap.input_values
            )
        )
        mutation_scope: Any = (
            "server_mutating_suspected" if server_mutated else ("client_only" if dom_mutated else "none")
        )

        new_routes: list[str] = []
        for snap in [s for s in (before_snap, *intermediate_snaps, after_snap) if s is not None]:
            if snap.normalized_route and snap.normalized_route not in self._known_routes and snap.normalized_route not in new_routes:
                new_routes.append(snap.normalized_route)

        new_apis: list[str] = []
        for ex in all_exchanges:
            key = (ex.method, ex.endpoint_pattern)
            label = f"{ex.method} {ex.endpoint_pattern}"
            if key not in self._known_apis and label not in new_apis:
                new_apis.append(label)

        return RuntimeObservationBundle(
            intent_id=intent.intent_id,
            intent_title=intent.title,
            testing_category=intent.testing_category.value,
            target_route=intent.target_route,
            runner_status=runner_status,
            failure_class=failure_class,
            failure_reason=failure_reason,
            prerequisite_logs=prereq_logs,
            auth_context_used=auth_used,
            credential_redacted=any_redacted,
            before_snapshot=before_snap,
            after_snapshot=after_snap,
            intermediate_snapshots=intermediate_snaps,
            step_results=step_results,
            api_exchanges=all_exchanges,
            http_5xx=list(dict.fromkeys(http_5xx)),
            http_4xx=list(dict.fromkeys(http_4xx)),
            console_errors=list(dict.fromkeys(all_console)),
            page_errors=list(dict.fromkeys(all_page_errors)),
            recovery_probe_console_errors=list(dict.fromkeys(all_recovery_probe_errors)),
            dialogs=list(all_dialogs[:8]),
            blocked_external_requests=list(dict.fromkeys(session.external_blocks))[:10],
            disabled_submit_observed=any_disabled_submit,
            server_state_mutated=server_mutated,
            mutation_scope=mutation_scope,
            newly_observed_routes=new_routes,
            newly_observed_apis=new_apis,
            budget=budget,
        )

    async def execute_intent(
        self,
        intent: TestIntentV5,
        is_confirmation_replay: bool = False,
    ) -> RuntimeObservationBundle:
        """Execute one TestIntentV5 in a self-contained BrowserSessionV5 lifecycle."""
        session = BrowserSessionV5(self.model.target_url, headless=self.config.headless)
        await session.start()
        try:
            return await self.execute_intent_in_session(session, intent, is_confirmation_replay=is_confirmation_replay)
        finally:
            await session.close()
