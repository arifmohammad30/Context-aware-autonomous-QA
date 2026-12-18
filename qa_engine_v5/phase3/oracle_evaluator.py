"""Phase 3 Batch 2: Generalized 7-Level Behavioral Oracle Evaluator & Environmental Error Filter.

Evaluates every OracleSpecV5 declared by Phase 2 Rev3 1-to-1 against a RuntimeObservationBundle:
- Computes strict differential signals (after - before) so pre-existing static banners/text
  never masquerade as newly triggered validation or functional behavior.
- Architecture-agnostic: accepts either client-side DOM/state signals OR server-side HTTP/API signals.
- Separates blocked / plan_invalid / execution_failed / environmental_failure / inconclusive /
  potential_defect / validated_defect cleanly.
- Supports bounded Hybrid LLM judgment for llm_grounded_behavioral_oracle (defaults to inconclusive
  in deterministic mode rather than guessing).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import re
from typing import Any
from urllib.parse import urlparse

from ..llm import HybridLLMClient
from ..phase2.models import OracleLevel, OracleSpecV5, TestIntentV5
from .models import (
    ExecutionFailureClass,
    OracleEvaluationResult,
    RuntimeObservationBundle,
    VerdictV5,
)

_ENV_CDN_ERROR_RE = re.compile(
    r"ERR_BLOCKED_BY_CLIENT|ERR_NAME_NOT_RESOLVED|ERR_INTERNET_DISCONNECTED|"
    r"(?:^|[\s:(])(\$|jQuery|bootstrap|gtag|ga|Popper|fbq)\s+is\s+not\s+defined",
    re.I,
)
_EXPECTED_AUTH_CONSOLE_RE = re.compile(
    r"status\s+of\s+(401|403)\b|\b(401\s*\(Unauthorized\)|403\s*\(Forbidden\))",
    re.I,
)
_REAL_JS_EXCEPTION_RE = re.compile(
    r"(pageerror:|TypeError|ReferenceError|SyntaxError|RangeError|URIError|EvalError|"
    r"Uncaught|Unhandled|Cannot\s+read\s+propert|is\s+not\s+a\s+function|is\s+not\s+defined|ChunkLoadError)",
    re.I,
)
_BENIGN_DEV_WARNING_RE = re.compile(r"^\s*(Warning:|Download the React DevTools|\[HMR\])", re.I)
_INSECURE_CONTEXT_API_RE = re.compile(
    r"(reading\s+'writeText'|navigator\.clipboard|clipboard\s+api|only\s+secure\s+origins|crypto\.subtle|not\s+a\s+secure\s+context)",
    re.I,
)
_REJECTION_TEXT_RE = re.compile(
    r"\b(invalid|incorrect|wrong|failed|failure|unauthori[sz]ed|denied|required|must\s+not\s+be\s+empty|"
    r"cannot\s+be\s+empty|please\s+enter|please\s+provide|not\s+valid|do\s+not\s+match|bad\s+credentials|"
    r"error|forbidden|epic\s+sadface|too\s+short|too\s+long|out\s+of\s+range)\b",
    re.I,
)
_PRICE_NUM_RE = re.compile(r"(\d+(?:[.,]\d{1,2})?)")


def _is_nonlocal_http_url(url: str) -> bool:
    p = urlparse(url or "")
    host = (p.hostname or "").lower()
    return p.scheme.lower() == "http" and host not in ("", "localhost", "127.0.0.1", "::1")


def classify_runtime_errors(
    obs: RuntimeObservationBundle,
    intent: TestIntentV5,
) -> tuple[list[str], list[str], list[str]]:
    """Separate real application JS/console errors from expected auth 401/403 and environmental noise."""
    raw_errs = list(obs.page_errors) + list(obs.console_errors)
    is_neg_auth = (
        intent.testing_category.value in ("authentication", "security")
        and (
            any(o.check_kind in ("auth_rejection", "validation_or_auth_rejection") for o in intent.oracles)
            or bool(re.search(r"invalid.?cred|negative.?auth|auth.*flow|login|empty submission", f"{intent.title} {intent.technique}", re.I))
        )
    )
    target_url = (obs.after_snapshot.url if obs.after_snapshot else "") or (
        obs.before_snapshot.url if obs.before_snapshot else ""
    )
    nonlocal_http = _is_nonlocal_http_url(target_url)

    real_errs: list[str] = []
    expected_auth_errs: list[str] = []
    env_errs: list[str] = []

    if obs.recovery_probe_console_errors:
        env_errs.extend(f"CSR recovery probe: {e[:120]}" for e in obs.recovery_probe_console_errors[:3])

    for err in raw_errs:
        if _BENIGN_DEV_WARNING_RE.search(err):
            continue
        if _ENV_CDN_ERROR_RE.search(err):
            env_errs.append(err[:160])
            continue
        if is_neg_auth and _EXPECTED_AUTH_CONSOLE_RE.search(err):
            expected_auth_errs.append(err[:160])
            continue
        if nonlocal_http and _INSECURE_CONTEXT_API_RE.search(err):
            env_errs.append(f"Insecure-context HTTP API: {err[:140]}")
            continue
        # Ignore console noise caused by an explicitly blocked external origin
        if obs.blocked_external_requests and "blocked" in err.lower():
            env_errs.append(err[:160])
            continue
        real_errs.append(err[:200])

    return real_errs, expected_auth_errs, list(dict.fromkeys(env_errs))


@dataclass
class DifferentialSignals:
    """Strict before-vs-after deltas so pre-existing page text never mimics newly triggered behavior."""

    new_validation_messages: list[str] = field(default_factory=list)
    new_alert_messages: list[str] = field(default_factory=list)
    new_invalid_fields: list[str] = field(default_factory=list)
    new_disabled_submits: list[str] = field(default_factory=list)
    route_changed: bool = False
    substate_changed: bool = False
    dom_text_changed: bool = False
    items_changed: bool = False
    input_values_changed: bool = False
    non_trivial_change: bool = False
    new_text_snippets: list[str] = field(default_factory=list)


def extract_differential_signals(obs: RuntimeObservationBundle) -> DifferentialSignals:
    b = obs.before_snapshot
    a = obs.after_snapshot
    if b is None or a is None:
        return DifferentialSignals(non_trivial_change=bool(obs.api_exchanges or obs.dialogs))

    b_val = set(b.validation_messages)
    b_alt = set(b.alert_messages)
    b_inv = set(b.invalid_form_fields)
    b_dis = set(b.disabled_submit_labels)

    new_val = [m for m in a.validation_messages if m not in b_val]
    new_alt = [m for m in a.alert_messages if m not in b_alt]
    new_inv = [f for f in a.invalid_form_fields if f not in b_inv]
    new_dis = [d for d in a.disabled_submit_labels if d not in b_dis]

    route_changed = b.normalized_route != a.normalized_route
    substate_changed = b.substate_id != a.substate_id
    dom_text_changed = b.visible_text_excerpt != a.visible_text_excerpt
    items_changed = b.item_entries != a.item_entries
    input_changed = b.input_values != a.input_values

    # Extract genuinely new visible text sentences
    b_segs = {s.strip() for s in re.split(r"[\n.|]+", b.visible_text_excerpt) if len(s.strip()) >= 3}
    new_segs = [
        s.strip()[:120]
        for s in re.split(r"[\n.|]+", a.visible_text_excerpt)
        if len(s.strip()) >= 3 and s.strip() not in b_segs
    ][:8]

    non_trivial = bool(
        route_changed
        or substate_changed
        or dom_text_changed
        or new_val
        or new_alt
        or new_inv
        or items_changed
        or obs.dialogs
        or obs.api_exchanges
    )
    return DifferentialSignals(
        new_validation_messages=new_val,
        new_alert_messages=new_alt,
        new_invalid_fields=new_inv,
        new_disabled_submits=new_dis,
        route_changed=route_changed,
        substate_changed=substate_changed,
        dom_text_changed=dom_text_changed,
        items_changed=items_changed,
        input_values_changed=input_changed,
        non_trivial_change=non_trivial,
        new_text_snippets=new_segs,
    )


def _extract_numeric_price(price_str: str) -> float | None:
    m = _PRICE_NUM_RE.search(price_str or "")
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


async def _evaluate_hybrid_llm_oracle(
    intent: TestIntentV5,
    oracle: OracleSpecV5,
    obs: RuntimeObservationBundle,
    diff: DifferentialSignals,
    llm_client: HybridLLMClient,
) -> OracleEvaluationResult:
    """Bounded Hybrid LLM oracle judge over compact before/after evidence deltas (never full HTML)."""
    payload = {
        "intent_title": intent.title,
        "testing_category": intent.testing_category.value,
        "oracle_level": oracle.oracle_level.value,
        "oracle_description": oracle.description,
        "expected_signal": oracle.expected_signal,
        "route_before": obs.before_snapshot.normalized_route if obs.before_snapshot else "",
        "route_after": obs.after_snapshot.normalized_route if obs.after_snapshot else "",
        "route_changed": diff.route_changed,
        "new_validation_messages": diff.new_validation_messages[:4],
        "new_alert_messages": diff.new_alert_messages[:4],
        "new_text_snippets": diff.new_text_snippets[:5],
        "items_before_count": len(obs.before_snapshot.item_entries) if obs.before_snapshot else 0,
        "items_after_count": len(obs.after_snapshot.item_entries) if obs.after_snapshot else 0,
        "items_after_sample": (obs.after_snapshot.item_entries[:4] if obs.after_snapshot else []),
        "api_statuses": [f"{e.method} {e.endpoint_pattern} -> {e.status_code}" for e in obs.api_exchanges[:6]],
        "dialogs": obs.dialogs[:3],
        "disabled_submit_observed": obs.disabled_submit_observed,
    }
    sys_prompt = (
        "You are a strict software testing oracle evaluator. Evaluate whether the runtime evidence "
        "PROVES the expected behavioral signal, CONTRADICTS it, or is INCONCLUSIVE. "
        "Rules: (1) NEVER mark 'passed' merely because there were no errors; require positive observed evidence. "
        "(2) Return 'failed' ONLY if the observed evidence clearly contradicts the expected behavior. "
        "(3) Otherwise return 'inconclusive'. "
        'Return strict JSON only: {"status": "passed"|"failed"|"inconclusive", "evidence_quote": "...", "reason": "..."}'
    )
    obs.budget.llm_calls += 1
    try:
        res, _ = await asyncio.to_thread(llm_client._call_sync, "phase3_oracle_judge", sys_prompt, payload)
    except Exception as exc:
        return OracleEvaluationResult(
            oracle_level=oracle.oracle_level.value,
            check_kind=oracle.check_kind,
            description=oracle.description,
            status="inconclusive",
            detail=f"Hybrid LLM oracle judge unavailable ({str(exc)[:80]}); retained inconclusive.",
            evidence_channels_used=["dom", "llm_judge"],
            llm_assisted=True,
        )

    if not isinstance(res, dict):
        return OracleEvaluationResult(
            oracle_level=oracle.oracle_level.value,
            check_kind=oracle.check_kind,
            description=oracle.description,
            status="inconclusive",
            detail="Hybrid LLM oracle judge returned non-JSON; retained inconclusive.",
            evidence_channels_used=["dom", "llm_judge"],
            llm_assisted=True,
        )
    st = str(res.get("status", "inconclusive")).lower()
    quote = str(res.get("evidence_quote", "")).strip()
    reason = str(res.get("reason", "")).strip()[:200]
    if st not in ("passed", "failed", "inconclusive") or (st in ("passed", "failed") and not quote):
        st = "inconclusive"
        reason = reason or "LLM judge did not provide a grounded evidence quote; downgraded to inconclusive."
    return OracleEvaluationResult(
        oracle_level=oracle.oracle_level.value,
        check_kind=oracle.check_kind,
        description=oracle.description,
        status=st,  # type: ignore[arg-type]
        detail=f"{reason} [evidence: {quote[:100]}]" if quote else reason,
        evidence_channels_used=["dom", "api", "llm_judge"],
        llm_assisted=True,
    )


async def _evaluate_single_oracle(
    intent: TestIntentV5,
    oracle: OracleSpecV5,
    obs: RuntimeObservationBundle,
    diff: DifferentialSignals,
    real_errors: list[str],
    expected_auth_errs: list[str],
    mode: str,
    llm_client: HybridLLMClient | None,
) -> OracleEvaluationResult:
    ck = oracle.check_kind
    lvl = oracle.oracle_level.value
    b = obs.before_snapshot
    a = obs.after_snapshot

    # --- 1. Technical Health ---
    if ck == "no_new_console_errors":
        if real_errors:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail=f"Observed {len(real_errors)} runtime browser/console error(s): {real_errors[0][:140]}",
                evidence_channels_used=["console"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="passed",
            detail="0 new application console/page errors observed",
            evidence_channels_used=["console"],
        )

    if ck == "no_5xx_network_errors":
        if obs.http_5xx:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail=f"Observed HTTP 5xx server error(s): {', '.join(obs.http_5xx[:3])}",
                evidence_channels_used=["network"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="passed",
            detail=f"0 HTTP 5xx errors across {len(obs.api_exchanges)} API exchange(s)",
            evidence_channels_used=["network"],
        )

    # --- 2. Explicit Requirement: Authentication & Validation Rejection ---
    if ck in (
        "auth_rejection",
        "validation_or_auth_rejection",
        "constraint_rejection",
        "pattern_constraint_rejection",
        "email_format_rejection",
    ):
        # Check for genuine auth bypass first on auth_rejection!
        if ck == "auth_rejection" and b is not None and a is not None:
            gained_logout = a.has_logout_control and not b.has_logout_control
            navigated_to_protected = (
                diff.route_changed
                and not a.has_login_form
                and bool(re.search(r"inventory|dashboard|account|profile|home|admin|basket", a.normalized_route, re.I))
            )
            if gained_logout or navigated_to_protected:
                return OracleEvaluationResult(
                    oracle_level=lvl,
                    check_kind=ck,
                    description=oracle.description,
                    status="failed",
                    detail=f"Authentication bypass: invalid credentials transitioned to authenticated view ({a.normalized_route})",
                    evidence_channels_used=["dom", "route"],
                )

        signals: list[str] = []
        channels: list[str] = []
        if obs.http_4xx or expected_auth_errs:
            signals.append(f"HTTP 4xx rejection ({obs.http_4xx[0] if obs.http_4xx else '401/403'})")
            channels.append("network")
        if diff.new_validation_messages:
            signals.append(f"new validation UI: '{diff.new_validation_messages[0][:80]}'")
            channels.append("dom")
        if diff.new_alert_messages and not diff.new_validation_messages:
            signals.append(f"new alert UI: '{diff.new_alert_messages[0][:80]}'")
            channels.append("dom")
        if diff.new_invalid_fields:
            signals.append(f"HTML5 constraint invalid on {', '.join(diff.new_invalid_fields[:3])}")
            channels.append("dom")
        if obs.disabled_submit_observed or diff.new_disabled_submits:
            signals.append("submit control disabled by client validation")
            channels.append("dom")
        if not signals and diff.new_text_snippets:
            rej_snip = next((s for s in diff.new_text_snippets if _REJECTION_TEXT_RE.search(s)), None)
            if rej_snip:
                signals.append(f"new rejection text: '{rej_snip[:80]}'")
                channels.append("dom")

        if signals:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="passed",
                detail="; ".join(signals[:3]),
                evidence_channels_used=list(dict.fromkeys(channels)),
            )
        # If submission navigated away cleanly without any rejection signal on a negative validation test -> potential defect
        if diff.route_changed and not obs.http_4xx and a is not None and not a.has_login_form:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail=f"Invalid/empty payload unexpectedly navigated from {b.normalized_route if b else '?'} to {a.normalized_route} without rejection",
                evidence_channels_used=["dom", "route"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail="No newly triggered validation message, HTML5 validity failure, disabled submit, or HTTP 4xx observed",
            evidence_channels_used=["dom", "network"],
        )

    if ck == "maxlength_enforced":
        fill_steps = [s for s in intent.steps if s.action == "fill" and s.input_value]
        if a is not None and fill_steps:
            sent_len = max(len(s.input_value or "") for s in fill_steps)
            observed_lens = [len(v) for v in a.input_values.values()]
            if any(0 < ol < sent_len for ol in observed_lens):
                return OracleEvaluationResult(
                    oracle_level=lvl,
                    check_kind=ck,
                    description=oracle.description,
                    status="passed",
                    detail=f"Input length truncated below sent length ({sent_len})",
                    evidence_channels_used=["dom"],
                )
            if diff.new_validation_messages or diff.new_invalid_fields or obs.http_4xx:
                return OracleEvaluationResult(
                    oracle_level=lvl,
                    check_kind=ck,
                    description=oracle.description,
                    status="passed",
                    detail="Overlong input rejected via validation/HTTP 4xx",
                    evidence_channels_used=["dom", "network"],
                )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail="Could not confirm maxlength truncation or rejection from observed field values",
            evidence_channels_used=["dom"],
        )

    if ck == "valid_form_acceptance":
        has_2xx_mut = any(ex.is_mutating and 200 <= ex.status_code < 300 for ex in obs.api_exchanges)
        if obs.http_5xx or real_errors:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail="Valid form submission triggered HTTP 5xx or runtime JS error",
                evidence_channels_used=["network", "console"],
            )
        if diff.new_invalid_fields:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail=f"Valid form unexpectedly blocked by HTML5 invalid fields: {', '.join(diff.new_invalid_fields[:3])}",
                evidence_channels_used=["dom"],
            )
        if has_2xx_mut or diff.route_changed or diff.new_alert_messages or diff.new_text_snippets:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="passed",
                detail="Valid form submission produced positive progression/confirmation without runtime errors",
                evidence_channels_used=["dom", "network"] if has_2xx_mut else ["dom"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail="No observable confirmation, route transition, or 2xx mutation response after valid form submit",
            evidence_channels_used=["dom", "network"],
        )

    # --- 3. Invariants ---
    if ck == "no_xss_execution_escaped_output":
        injected = a.injected_xss_node_count if a else 0
        xss_dialogs = [d for d in obs.dialogs if re.search(r"qa_probe|qa_xss|xss|1", d, re.I)]
        if injected > 0 or xss_dialogs:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail=f"XSS execution/injection detected: injected_nodes={injected}, dialogs={xss_dialogs[:2]}",
                evidence_channels_used=["dom", "dialogs"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="passed",
            detail="0 executable script/event-handler nodes injected and 0 unexpected alert dialogs fired",
            evidence_channels_used=["dom", "dialogs"],
        )

    if ck == "graceful_input_handling":
        if obs.http_5xx or real_errors:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail="Special/boundary input triggered HTTP 5xx or JS runtime error",
                evidence_channels_used=["network", "console"],
            )
        if diff.non_trivial_change or obs.disabled_submit_observed:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="passed",
                detail="Application handled input gracefully with observable UI/API response and 0 crashes",
                evidence_channels_used=["dom", "network"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail="No crashes, but no observable UI or API response confirmed input processing",
            evidence_channels_used=["dom", "network"],
        )

    if ck == "no_horizontal_overflow":
        if a is None:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="inconclusive",
                detail="No post-viewport DOM snapshot available",
                evidence_channels_used=["layout"],
            )
        if a.has_horizontal_overflow:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail=f"Horizontal overflow at {a.viewport_width}x{a.viewport_height}: scrollWidth={a.scroll_width}px > innerWidth={a.viewport_width}px",
                evidence_channels_used=["layout"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="passed",
            detail=f"No horizontal overflow at {a.viewport_width}x{a.viewport_height} (scrollWidth={a.scroll_width}px)",
            evidence_channels_used=["layout"],
        )

    if ck == "accessible_name_and_focus_invariant":
        if a is None:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="inconclusive",
                detail="No post-assert DOM snapshot available",
                evidence_channels_used=["a11y"],
            )
        if a.focused_tag and a.focused_accessible_name:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="passed",
                detail=f"Focused <{a.focused_tag}> has accessible name '{a.focused_accessible_name[:60]}' (focus_ring={a.focus_visible_ring})",
                evidence_channels_used=["a11y"],
            )
        if a.focused_tag and not a.focused_accessible_name:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail=f"Focused interactive <{a.focused_tag}> lacks an accessible name",
                evidence_channels_used=["a11y"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail="Target element was not focused after assert step; accessible name not conclusively verified",
            evidence_channels_used=["a11y"],
        )

    if ck == "reload_state_invariant":
        if b is None or a is None:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="inconclusive",
                detail="Missing pre/post reload snapshots",
                evidence_channels_used=["dom", "route"],
            )
        if obs.http_5xx or real_errors or a.visible_text_length == 0:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail=f"Reload degraded page (text_len={a.visible_text_length}, 5xx={len(obs.http_5xx)}, js_errs={len(real_errors)})",
                evidence_channels_used=["dom", "network", "console"],
            )
        if a.normalized_route == b.normalized_route and a.interactive_control_count > 0:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="passed",
                detail=f"Route {a.normalized_route} recovered cleanly after reload with {a.interactive_control_count} interactive controls",
                evidence_channels_used=["dom", "route"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail=f"Reload shifted route ({b.normalized_route} -> {a.normalized_route}) without hard errors",
            evidence_channels_used=["dom", "route"],
        )

    # --- 4. Metamorphic Relations ---
    if ck == "sort_order_monotonicity":
        prices = [p for it in (a.item_entries if a else []) if (p := _extract_numeric_price(it.get("price", ""))) is not None]
        if len(prices) >= 2:
            is_asc = all(prices[i] <= prices[i + 1] for i in range(len(prices) - 1))
            is_desc = all(prices[i] >= prices[i + 1] for i in range(len(prices) - 1))
            if is_asc or is_desc:
                direction = "ascending" if is_asc else "descending"
                return OracleEvaluationResult(
                    oracle_level=lvl,
                    check_kind=ck,
                    description=oracle.description,
                    status="passed",
                    detail=f"Verified monotonic {direction} order across {len(prices)} items ({prices[:5]})",
                    evidence_channels_used=["dom"],
                )
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail=f"Sort monotonicity violated: observed prices {prices[:6]} are neither ascending nor descending",
                evidence_channels_used=["dom"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail=f"Fewer than 2 numeric prices extracted ({len(prices)}) to check monotonicity",
            evidence_channels_used=["dom"],
        )

    if ck == "search_clear_metamorphic_invariant":
        if b is not None and a is not None and b.item_entries and a.item_entries:
            if len(a.item_entries) >= len(b.item_entries):
                return OracleEvaluationResult(
                    oracle_level=lvl,
                    check_kind=ck,
                    description=oracle.description,
                    status="passed",
                    detail=f"Item list preserved/restored ({len(b.item_entries)} -> {len(a.item_entries)} items)",
                    evidence_channels_used=["dom"],
                )
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail=f"Clearing search did not restore baseline items ({len(b.item_entries)} -> {len(a.item_entries)})",
                evidence_channels_used=["dom"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail="Baseline/post item list not observable for metamorphic search-clear comparison",
            evidence_channels_used=["dom"],
        )

    # --- 5. Cross-Component Consistency ---
    if ck in ("cross_route_item_price_consistency", "cross_route_detail_consistency"):
        src_items = b.item_entries if b else []
        dst_items = a.item_entries if a else []
        if src_items and dst_items:
            src_prices = {it.get("price", "").strip() for it in src_items if it.get("price", "").strip()}
            dst_prices = {it.get("price", "").strip() for it in dst_items if it.get("price", "").strip()}
            src_titles = {it.get("title", "").strip().lower() for it in src_items if it.get("title", "").strip()}
            dst_titles = {it.get("title", "").strip().lower() for it in dst_items if it.get("title", "").strip()}
            overlap_title = src_titles & dst_titles
            overlap_price = src_prices & dst_prices
            if overlap_title or overlap_price:
                return OracleEvaluationResult(
                    oracle_level=lvl,
                    check_kind=ck,
                    description=oracle.description,
                    status="passed",
                    detail=f"Cross-route consistency confirmed (matching titles={len(overlap_title)}, prices={len(overlap_price)})",
                    evidence_channels_used=["dom", "route"],
                )
            if src_prices and dst_prices:
                return OracleEvaluationResult(
                    oracle_level=lvl,
                    check_kind=ck,
                    description=oracle.description,
                    status="failed",
                    detail=f"Cross-route price mismatch: source={sorted(src_prices)[:3]} vs destination={sorted(dst_prices)[:3]}",
                    evidence_channels_used=["dom", "route"],
                )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail=f"Insufficient item/price pairs across source ({len(src_items)}) and destination ({len(dst_items)}) views",
            evidence_channels_used=["dom", "route"],
        )

    # --- 6. State Transitions & Async / API-UI Consistency ---
    if ck in ("input_and_filter_state_transition", "standalone_input_dom_update", "runtime_discovered_state_check"):
        if diff.non_trivial_change:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="passed",
                detail="Observed concrete DOM/state update after interaction",
                evidence_channels_used=["dom", "route"] if diff.route_changed else ["dom"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail="No observable DOM, item-list, or route change detected after interaction",
            evidence_channels_used=["dom"],
        )

    if ck == "workflow_route_progression":
        visited_routes = [s.route_after for s in obs.step_results if s.route_after]
        distinct_routes = list(dict.fromkeys(visited_routes))
        if len(distinct_routes) >= 2:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="passed",
                detail=f"Workflow progressed across {len(distinct_routes)} routes: {' -> '.join(distinct_routes[:4])}",
                evidence_channels_used=["route", "dom"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail=f"Workflow did not progress across multiple distinct routes ({distinct_routes})",
            evidence_channels_used=["route"],
        )

    if ck in ("async_ui_settle", "api_ui_sync_after_async"):
        if obs.http_5xx or real_errors:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail="Async operation triggered HTTP 5xx or JS error",
                evidence_channels_used=["network", "console"],
            )
        if ck == "api_ui_sync_after_async" and obs.api_exchanges and diff.non_trivial_change:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="passed",
                detail=f"Synced {len(obs.api_exchanges)} API exchange(s) with observable DOM update",
                evidence_channels_used=["network", "dom"],
            )
        if ck == "async_ui_settle" and (diff.non_trivial_change or obs.api_exchanges):
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="passed",
                detail="Async interaction settled with observable DOM/API update and 0 runtime errors",
                evidence_channels_used=["dom", "network"] if obs.api_exchanges else ["dom"],
            )
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail="No delayed DOM update or API completion observed within async settle window",
            evidence_channels_used=["dom", "network"],
        )

    # --- 7. Hybrid LLM Behavioral Oracle ---
    if ck == "llm_grounded_behavioral_oracle":
        if obs.http_5xx or real_errors:
            return OracleEvaluationResult(
                oracle_level=lvl,
                check_kind=ck,
                description=oracle.description,
                status="failed",
                detail="Triggered hard runtime 5xx/JS error during LLM-proposed behavioral scenario",
                evidence_channels_used=["network", "console"],
            )
        if mode == "hybrid" and llm_client is not None:
            return await _evaluate_hybrid_llm_oracle(intent, oracle, obs, diff, llm_client)
        return OracleEvaluationResult(
            oracle_level=lvl,
            check_kind=ck,
            description=oracle.description,
            status="inconclusive",
            detail="Prose LLM behavioral oracle requires Hybrid LLM judge; retained inconclusive in deterministic mode",
            evidence_channels_used=["dom"],
        )

    return OracleEvaluationResult(
        oracle_level=lvl,
        check_kind=ck,
        description=oracle.description,
        status="inconclusive",
        detail=f"No specialized deterministic evaluator for check_kind='{ck}'; retained inconclusive",
        evidence_channels_used=["dom"],
    )


async def evaluate_intent_oracles(
    intent: TestIntentV5,
    obs: RuntimeObservationBundle,
    mode: str = "deterministic",
    llm_client: HybridLLMClient | None = None,
) -> tuple[VerdictV5, ExecutionFailureClass, str, list[OracleEvaluationResult], list[str], str]:
    """Evaluate all OracleSpecV5 entries for an executed TestIntentV5.

    Returns:
      (verdict, failure_class, oracle_reason, oracle_results, filtered_env_errors, fault_signature)
    """
    real_errors, expected_auth_errs, env_errors = classify_runtime_errors(obs, intent)

    # 1. Pre-oracle execution/policy gates (NEVER misclassify setup/plan/policy issues as app defects!)
    if obs.runner_status == "blocked":
        return (
            "blocked",
            obs.failure_class,
            obs.failure_reason or "Intent blocked by policy or missing prerequisites.",
            [],
            env_errors,
            "",
        )

    if obs.runner_status in ("plan_invalid", "setup_failed", "step_failed"):
        return (
            "execution_failed",
            obs.failure_class,
            obs.failure_reason or "Step execution failed before behavioral oracle could be evaluated.",
            [],
            env_errors,
            "",
        )

    diff = extract_differential_signals(obs)

    # 2. Evaluate EVERY declared OracleSpecV5 1-to-1
    oracle_results: list[OracleEvaluationResult] = []
    for spec in intent.oracles:
        res = await _evaluate_single_oracle(
            intent=intent,
            oracle=spec,
            obs=obs,
            diff=diff,
            real_errors=real_errors,
            expected_auth_errs=expected_auth_errs,
            mode=mode,
            llm_client=llm_client,
        )
        oracle_results.append(res)

    # 3. Hard application defect signals take precedence over soft behavioral passes
    if obs.http_5xx:
        sig = f"http_5xx:{obs.http_5xx[0]}"
        return (
            "validated_defect",
            "none",
            f"Server HTTP 5xx failure observed: {', '.join(obs.http_5xx[:3])}",
            oracle_results,
            env_errors,
            sig,
        )

    if real_errors:
        is_hard_js = any(_REAL_JS_EXCEPTION_RE.search(e) for e in real_errors)
        sig = f"js_exception:{real_errors[0][:80]}" if is_hard_js else f"console_error:{real_errors[0][:80]}"
        verdict_e: VerdictV5 = "validated_defect" if is_hard_js else "potential_defect"
        return (
            verdict_e,
            "none",
            f"Application runtime error observed: {real_errors[0][:180]}",
            oracle_results,
            env_errors,
            sig,
        )

    # 4. Pure environmental interference with no observable app behavior
    if env_errors and not diff.non_trivial_change and not obs.recovery_probe_console_errors:
        return (
            "inconclusive",
            "environmental_failure",
            f"Environmental artifact observed without app response: {env_errors[0][:140]}",
            oracle_results,
            env_errors,
            "",
        )

    # 5. Primary behavioral oracle aggregation (excluding technical_health)
    primary = [r for r in oracle_results if r.oracle_level != OracleLevel.TECHNICAL_HEALTH.value]
    failed_primary = [r for r in primary if r.status == "failed"]
    if failed_primary:
        fp = failed_primary[0]
        high_conf_checks = {
            "auth_rejection",
            "no_xss_execution_escaped_output",
            "sort_order_monotonicity",
            "no_horizontal_overflow",
            "cross_route_item_price_consistency",
        }
        cand_v: VerdictV5 = "validated_defect" if fp.check_kind in high_conf_checks else "potential_defect"
        sig = f"oracle_failed:{fp.check_kind}:{fp.detail[:60]}"
        return (
            cand_v,
            "none",
            f"Primary behavioral oracle failed ({fp.check_kind}): {fp.detail}",
            oracle_results,
            env_errors,
            sig,
        )

    if primary:
        inc_primary = [r for r in primary if r.status == "inconclusive"]
        if inc_primary:
            return (
                "inconclusive",
                "none",
                f"Execution completed cleanly, but behavioral oracle ({inc_primary[0].check_kind}) was inconclusive: {inc_primary[0].detail}",
                oracle_results,
                env_errors,
                "",
            )
        passed_primary = [r for r in primary if r.status == "passed"]
        if passed_primary:
            return (
                "passed",
                "none",
                f"Behavioral oracle verified ({passed_primary[0].check_kind}): {passed_primary[0].detail}",
                oracle_results,
                env_errors,
                "",
            )

    # 6. Exploratory-only intent (technical health only, zero crashes)
    if intent.verification_mode == "exploratory_only":
        return (
            "passed",
            "none",
            "Exploratory execution completed with clean technical health (0 HTTP 5xx, 0 uncaught JS errors).",
            oracle_results,
            env_errors,
            "",
        )

    return (
        "inconclusive",
        "none",
        "Execution completed without runtime errors, but no assertive behavioral oracle signal was verified.",
        oracle_results,
        env_errors,
        "",
    )
