from __future__ import annotations

import hashlib
import re
from urllib.parse import urlparse

_NUM_SEG_RE = re.compile(r"^\d+$")
_UUID_SEG_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX_SEG_RE = re.compile(r"^[0-9a-fA-F]{16,}$")
_PAGE_NUM_RE = re.compile(r"^(page[-_])\d+(\.[a-z0-9]+)?$", re.I)
_SLUG_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,}_\d+$", re.I)
_DYNAMIC_NUM_RE = re.compile(r"\b\d+\b")


def _normalize_segment(seg: str) -> str:
    if _NUM_SEG_RE.match(seg) or _UUID_SEG_RE.match(seg) or _HEX_SEG_RE.match(seg):
        return "{id}"
    m_page = _PAGE_NUM_RE.match(seg)
    if m_page:
        return f"{m_page.group(1)}{{id}}{m_page.group(2) or ''}"
    if _SLUG_ID_RE.match(seg):
        return "{slug}_{id}"
    return seg


def normalize_route_pattern(url: str) -> str:
    """Normalize concrete URLs into structural route templates (/products/19 -> /products/{id}, page-2.html -> page-{id}.html)."""
    parsed = urlparse(url)
    path = parsed.path or "/"
    segs = [s for s in path.split("/") if s]
    norm_segs = [_normalize_segment(s) for s in segs]
    base = "/" + "/".join(norm_segs)

    # Preserve SPA hash routes (e.g. /#/search?q=apple -> /#/search?q=*)
    if parsed.fragment and parsed.fragment.startswith("/"):
        frag_path, _, frag_q = parsed.fragment.partition("?")
        f_segs = [s for s in frag_path.split("/") if s]
        f_norm = [_normalize_segment(s) for s in f_segs]
        frag_base = "/#/" + "/".join(f_norm)
        if frag_q:
            keys = sorted({p.split("=")[0] for p in frag_q.split("&") if p})
            if keys:
                return f"{frag_base}?{'&'.join(f'{k}=*' for k in keys[:3])}"
        return frag_base

    if parsed.query:
        keys = sorted({p.split("=")[0] for p in parsed.query.split("&") if p})
        if keys:
            return f"{base}?{'&'.join(f'{k}=*' for k in keys[:3])}"
    return base


def compute_template_id(
    route_pattern: str,
    landmark_signature: str,
    auth_state: str = "unknown",
) -> str:
    """Tier 1 (Macro-State): structural page template invariant to dynamic data and temporary overlays.
    Separates genuinely distinct views sharing a route (e.g. anonymous vs authenticated, or different main-region shells).
    """
    raw = f"tpl|{route_pattern}|{auth_state}|{landmark_signature}"
    return "tpl_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def _normalize_alert(text: str) -> str:
    cleaned = _DYNAMIC_NUM_RE.sub("#", text.strip().lower())
    return re.sub(r"\s+", " ", cleaned)[:80]


def api_status_bucket(status_codes: list[int]) -> str:
    if not status_codes:
        return "none"
    if any(s >= 500 for s in status_codes):
        return "server_5xx"
    if any(400 <= s < 500 for s in status_codes):
        return "client_4xx"
    if any(200 <= s < 300 for s in status_codes):
        return "ok_2xx"
    return "other"


def compute_substate_id(
    template_id: str,
    active_modal_title: str | None,
    selected_tabs: list[str],
    alert_messages: list[str],
    status_bucket: str = "none",
    active_overlay_kind: str | None = None,
) -> str:
    """Tier 2 (Micro-State): distinct interactive condition inside a PageTemplate."""
    ov_tok = (active_overlay_kind or "none").strip().lower()[:20]
    modal_tok = (active_modal_title or "").strip().lower()[:50]
    tabs_tok = ",".join(sorted(t.strip().lower()[:30] for t in selected_tabs if t.strip()))
    alerts_tok = ",".join(sorted({_normalize_alert(a) for a in alert_messages if a.strip()})[:4])
    raw = f"sub|{template_id}|ov:{ov_tok}|m:{modal_tok}|t:{tabs_tok}|a:{alerts_tok}|api:{status_bucket}"
    return "sub_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]
