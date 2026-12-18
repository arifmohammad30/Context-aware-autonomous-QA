from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .models import FunctionalityTestContext, KBEntryV5, RetrievedKBHitV5, TestingCategory

_KB_DATA_DIR = Path(__file__).resolve().parent / "kb_data"
_TOKEN_RE = re.compile(r"[a-z0-9]+")

_INSECURE_CONTEXT_ERR_RE = re.compile(
    r"reading\s+'(writeText|readText|clipboard|credentials|locks|wakeLock|serviceWorker|usb|bluetooth|hid|serial)'|"
    r"navigator\.clipboard\s+is\s+undefined|insecure-context\s+capability\s+limitation",
    re.I,
)
_ENV_MASKED_ERR_RE = re.compile(
    r"ERR_BLOCKED_BY_CLIENT|origin\s+isolation\s+blocked|environmental\s+artifact|\$\s+is\s+not\s+defined",
    re.I,
)

_SYNONYMS: dict[str, tuple[str, ...]] = {
    "signin": ("login", "auth", "authentication", "password", "credential"),
    "login": ("signin", "auth", "authentication", "credential", "password"),
    "signup": ("register", "registration", "account", "onboarding"),
    "register": ("signup", "registration", "account", "password"),
    "cart": ("basket", "checkout", "commerce", "quantity", "order"),
    "basket": ("cart", "checkout", "commerce", "quantity", "order"),
    "search": ("filter", "query", "lookup", "find"),
    "filter": ("search", "query", "category", "sort"),
    "sort": ("order", "price", "numeric", "compare", "listing"),
    "dropdown": ("select", "combobox", "option", "listbox"),
    "modal": ("dialog", "overlay", "popup", "backdrop"),
    "xhr": ("ajax", "api", "fetch", "rest", "async"),
    "ajax": ("xhr", "api", "fetch", "rest", "async"),
    "pagination": ("table", "listing", "grid", "page"),
    "xss": ("script", "injection", "escaping", "sanitization", "security"),
    "idor": ("bola", "authorization", "access", "permission"),
    "a11y": ("accessibility", "wcag", "aria", "keyboard", "focus"),
    "locale": ("language", "i18n", "localization", "currency", "translation"),
}

# Deterministic mapping from raw KB categories to the 22 TestingCategory taxonomy
_CATEGORY_MAP: dict[str, list[TestingCategory]] = {
    "boundary_value_analysis": [TestingCategory.INPUT_VALIDATION, TestingCategory.BUSINESS_LOGIC],
    "equivalence_partitioning": [TestingCategory.INPUT_VALIDATION, TestingCategory.FORM],
    "decision_table": [TestingCategory.BUSINESS_LOGIC, TestingCategory.FORM],
    "state_transition": [TestingCategory.STATE, TestingCategory.WORKFLOW],
    "workflow": [TestingCategory.WORKFLOW, TestingCategory.FUNCTIONAL],
    "negative_testing": [TestingCategory.INPUT_VALIDATION, TestingCategory.ERROR_HANDLING],
    "authentication": [TestingCategory.AUTHENTICATION, TestingCategory.SECURITY],
    "registration_recovery": [TestingCategory.AUTHENTICATION, TestingCategory.FORM, TestingCategory.RECOVERY],
    "authorization": [TestingCategory.AUTHORIZATION, TestingCategory.SECURITY],
    "session_management": [TestingCategory.AUTHENTICATION, TestingCategory.RECOVERY, TestingCategory.STATE],
    "crud_testing": [TestingCategory.FUNCTIONAL, TestingCategory.DATA_INTEGRITY, TestingCategory.STATE],
    "search_filter": [TestingCategory.FUNCTIONAL, TestingCategory.BUSINESS_LOGIC, TestingCategory.DATA_INTEGRITY],
    "pagination_table": [TestingCategory.DATA_INTEGRITY, TestingCategory.NAVIGATION, TestingCategory.UI_ELEMENT],
    "forms": [TestingCategory.FORM, TestingCategory.INPUT_VALIDATION],
    "selection_controls": [TestingCategory.UI_ELEMENT, TestingCategory.FORM],
    "file_upload": [TestingCategory.FORM, TestingCategory.INPUT_VALIDATION, TestingCategory.SECURITY],
    "api_testing": [TestingCategory.ASYNCHRONOUS, TestingCategory.DATA_INTEGRITY, TestingCategory.ERROR_HANDLING],
    "error_handling": [TestingCategory.ERROR_HANDLING, TestingCategory.RECOVERY],
    "async_timing": [TestingCategory.ASYNCHRONOUS, TestingCategory.PERFORMANCE, TestingCategory.STATE],
    "modals_overlays": [TestingCategory.UI_ELEMENT, TestingCategory.VISUAL, TestingCategory.STATE],
    "browser_dialogs": [TestingCategory.UI_ELEMENT, TestingCategory.FUNCTIONAL],
    "navigation": [TestingCategory.NAVIGATION, TestingCategory.WORKFLOW],
    "dynamic_dom": [TestingCategory.UI_ELEMENT, TestingCategory.ASYNCHRONOUS, TestingCategory.STATE],
    "media_showcase": [TestingCategory.VISUAL, TestingCategory.UI_ELEMENT],
    "i18n": [TestingCategory.LOCALIZATION, TestingCategory.DATA_INTEGRITY],
    "accessibility": [TestingCategory.ACCESSIBILITY, TestingCategory.UI_ELEMENT],
    "wcag22_usability": [TestingCategory.ACCESSIBILITY, TestingCategory.USABILITY, TestingCategory.VISUAL],
    "coverage_expansion": [TestingCategory.FUNCTIONAL, TestingCategory.NAVIGATION],
    "defect_clustering": [TestingCategory.ERROR_HANDLING, TestingCategory.FUNCTIONAL],
    "output_encoding_xss": [TestingCategory.SECURITY, TestingCategory.INPUT_VALIDATION],
    "csrf_mutation_integrity": [TestingCategory.SECURITY, TestingCategory.DATA_INTEGRITY],
    "api_authorization": [TestingCategory.AUTHORIZATION, TestingCategory.SECURITY],
    "history_routing": [TestingCategory.NAVIGATION, TestingCategory.RECOVERY, TestingCategory.STATE],
    "spa_input_events": [TestingCategory.UI_ELEMENT, TestingCategory.FORM, TestingCategory.INPUT_VALIDATION],
    # Historical Defect KB categories
    "historical_ui_defect": [TestingCategory.UI_ELEMENT, TestingCategory.VISUAL, TestingCategory.STATE],
    "historical_runtime_defect": [TestingCategory.ERROR_HANDLING, TestingCategory.ASYNCHRONOUS],
    "historical_auth_defect": [TestingCategory.AUTHENTICATION, TestingCategory.SECURITY],
    "historical_listing_defect": [TestingCategory.DATA_INTEGRITY, TestingCategory.BUSINESS_LOGIC],
    "historical_dom_defect": [TestingCategory.UI_ELEMENT, TestingCategory.ACCESSIBILITY, TestingCategory.VISUAL],
    "historical_search_defect": [TestingCategory.FUNCTIONAL, TestingCategory.BUSINESS_LOGIC, TestingCategory.DATA_INTEGRITY],
    "historical_form_defect": [TestingCategory.FORM, TestingCategory.INPUT_VALIDATION],
    "historical_input_defect": [TestingCategory.INPUT_VALIDATION, TestingCategory.FORM],
    "historical_wiring_defect": [TestingCategory.FUNCTIONAL, TestingCategory.UI_ELEMENT],
    "historical_commerce_defect": [TestingCategory.BUSINESS_LOGIC, TestingCategory.DATA_INTEGRITY, TestingCategory.WORKFLOW],
    "historical_concurrency_defect": [TestingCategory.ASYNCHRONOUS, TestingCategory.STATE, TestingCategory.DATA_INTEGRITY],
    "historical_async_defect": [TestingCategory.ASYNCHRONOUS, TestingCategory.ERROR_HANDLING],
    "historical_async_race_defect": [TestingCategory.ASYNCHRONOUS, TestingCategory.STATE],
    "historical_dialog_defect": [TestingCategory.UI_ELEMENT, TestingCategory.FUNCTIONAL],
    "historical_upload_defect": [TestingCategory.FORM, TestingCategory.INPUT_VALIDATION],
    "historical_i18n_defect": [TestingCategory.LOCALIZATION, TestingCategory.DATA_INTEGRITY],
    "historical_layout_defect": [TestingCategory.VISUAL, TestingCategory.RESPONSIVE],
    "historical_validation_defect": [TestingCategory.INPUT_VALIDATION, TestingCategory.ERROR_HANDLING],
    "historical_routing_defect": [TestingCategory.NAVIGATION, TestingCategory.RECOVERY],
    "historical_authz_defect": [TestingCategory.AUTHORIZATION, TestingCategory.SECURITY],
    "historical_api_authz_defect": [TestingCategory.AUTHORIZATION, TestingCategory.SECURITY, TestingCategory.ASYNCHRONOUS],
    "historical_xss_defect": [TestingCategory.SECURITY, TestingCategory.INPUT_VALIDATION],
    "historical_error_leak_defect": [TestingCategory.SECURITY, TestingCategory.ERROR_HANDLING],
    "historical_workflow_defect": [TestingCategory.WORKFLOW, TestingCategory.STATE, TestingCategory.DATA_INTEGRITY],
}


def _infer_required_capabilities(raw: dict[str, Any], cats: list[TestingCategory]) -> list[str]:
    req: list[str] = []
    cat_key = str(raw.get("category") or "").lower()
    blob = f"{cat_key} {raw.get('title', '')} {' '.join(raw.get('applicable_surfaces') or [])}".lower()
    if "file_upload" in cat_key or "file upload" in blob or "upload" in cat_key:
        req.append("has_file_input")
    if "bola" in blob or "bfla" in blob or "idor" in blob or cat_key in ("api_authorization", "historical_api_authz_defect"):
        req.append("has_object_id_endpoint")
    if "browser_dialog" in cat_key or "dialog" in cat_key or "alert" in blob:
        req.append("has_dialog_trigger")
    if "pagination" in cat_key or "table" in cat_key:
        req.append("has_table_or_pagination")
    if "search" in cat_key or "filter" in cat_key:
        req.append("has_search_or_sort")
    if TestingCategory.INPUT_VALIDATION in cats or TestingCategory.FORM in cats:
        req.append("has_inputs")
    if "boundary" in blob or "numeric" in blob or "quantity" in blob:
        req.append("has_numeric_input")
    if TestingCategory.AUTHENTICATION in cats:
        req.append("has_auth_signals")
    if "api endpoint" in blob or cat_key == "api_testing":
        req.append("has_api")
    elif TestingCategory.ASYNCHRONOUS in cats:
        req.append("has_async_signals")
    if "commerce" in blob or "cart" in blob or "checkout" in blob:
        req.append("has_commerce_signals")
    if TestingCategory.LOCALIZATION in cats:
        req.append("has_locale_signals")
    if TestingCategory.WORKFLOW in cats:
        req.append("has_workflows")
    return list(dict.fromkeys(req))


def _infer_defect_layer(raw: dict[str, Any]) -> str:
    src = raw.get("source") or "testing_kb"
    if src == "testing_kb":
        return "methodology"
    if src == "learned_history":
        return "local_validated_memory"
    # Distinguish traceable historical bug archetypes (with empirical study / CWE / concrete trigger) vs general patterns
    ref = str(raw.get("source_reference") or "").lower()
    if any(k in ref for k in ("cwe-", "bugsjs", "ocariza", "mutlu", "owasp api", "owasp wstg")):
        return "historical_bug"
    return "general_pattern"


def is_confirmable_learned_defect(rec: dict[str, Any]) -> tuple[bool, str]:
    """Gatekeeper: only confirmed, non-environmental Phase 3 defects may enter local_validated_memory."""
    verdict = str(rec.get("verdict") or "").lower()
    if verdict not in ("validated_defect", "potential_defect"):
        return False, "not_a_defect_verdict"
    reason = str(rec.get("oracle_reason") or "")
    console_txt = " ".join(str(x) for x in (rec.get("new_console_errors") or []))
    combined = f"{reason} {console_txt}"
    if _ENV_MASKED_ERR_RE.search(combined) and verdict != "validated_defect":
        return False, "environmental_artifact"
    if "environmental artifact" in reason.lower() or "origin isolation blocked" in reason.lower():
        return False, "environmental_artifact"
    url_ctx = str(rec.get("application_url") or rec.get("url_before") or "")
    parsed = urlparse(url_ctx) if url_ctx else None
    is_nonlocal_http = bool(
        parsed and parsed.scheme.lower() == "http" and (parsed.hostname or "").lower() not in ("", "localhost", "127.0.0.1", "::1")
    )
    if _INSECURE_CONTEXT_ERR_RE.search(combined) and (verdict == "potential_defect" or is_nonlocal_http or not url_ctx):
        return False, "insecure_context_http_limitation"
    if verdict == "potential_defect" and rec.get("reproduced_on_confirmation") is not True:
        return False, "unconfirmed_potential_defect"
    return True, "ok"


def _stem(word: str) -> str:
    if len(word) <= 4 or word.isdigit():
        return word
    for suffix, min_root in (("ations", 4), ("ation", 4), ("ings", 4), ("ing", 4), ("ies", 3), ("ed", 4), ("es", 4), ("s", 4)):
        if word.endswith(suffix) and len(word) - len(suffix) >= min_root:
            return (word[: -len(suffix)] + "y") if suffix == "ies" else word[: -len(suffix)]
    return word


def _tokenize(text: str, expand_synonyms: bool = False) -> list[str]:
    raw = _TOKEN_RE.findall((text or "").lower())
    out: list[str] = []
    for w in raw:
        out.append(w)
        st = _stem(w)
        if st != w:
            out.append(st)
    if expand_synonyms:
        for w in raw:
            if w in _SYNONYMS:
                out.extend(_SYNONYMS[w])
    return out


def _load_v5_kb_entries(filename: str) -> list[KBEntryV5]:
    p = _KB_DATA_DIR / filename
    if not p.exists():
        return []
    raw_list = json.loads(p.read_text(encoding="utf-8"))
    out: list[KBEntryV5] = []
    for raw in raw_list:
        cat_key = str(raw.get("category") or "").lower()
        mapped_cats = _CATEGORY_MAP.get(cat_key, [TestingCategory.FUNCTIONAL])
        req_caps = _infer_required_capabilities(raw, mapped_cats)
        layer = _infer_defect_layer(raw)
        out.append(
            KBEntryV5(
                entry_id=raw["entry_id"],
                source=raw.get("source", "testing_kb"),
                defect_layer=layer,  # type: ignore[arg-type]
                source_reference=raw.get("source_reference", ""),
                source_url=raw.get("source_url", ""),
                title=raw["title"],
                category=cat_key,
                testing_categories=mapped_cats,
                required_capabilities=req_caps,
                testing_technique=raw.get("testing_technique", ""),
                domain_tags=raw.get("domain_tags") or [],
                principle_or_pattern=raw.get("principle_or_pattern", ""),
                applicable_surfaces=raw.get("applicable_surfaces") or [],
                test_strategy=raw.get("test_strategy", ""),
                expected_behavior=raw.get("expected_behavior", ""),
                concrete_test_vectors=raw.get("concrete_test_vectors") or [],
                oracle_checks=raw.get("oracle_checks") or [],
                anti_patterns_or_false_positives=raw.get("anti_patterns_or_false_positives", ""),
                empirical_prevalence=raw.get("empirical_prevalence", ""),
                recommended_input_profile=raw.get("recommended_input_profile", "normal"),
                severity_weight=float(raw.get("severity_weight", 0.6)),
            )
        )
    return out


class DualRAGRetrieverV5:
    """4-Stage Hybrid Dual-RAG Retriever:
    1) Metadata/Category filtering against the 22 TestingCategory taxonomy,
    2) Field-weighted BM25/TF-IDF + QA synonym similarity,
    3) Capability matching against LocalFunctionalityContext,
    4) Evidence-based reranking (prioritizing local_validated_memory & observed risks/rules).
    """

    def __init__(
        self,
        testing_entries: list[KBEntryV5] | None = None,
        defect_entries: list[KBEntryV5] | None = None,
    ) -> None:
        self.testing_entries: list[KBEntryV5] = (
            list(testing_entries) if testing_entries is not None else _load_v5_kb_entries("testing_kb.json")
        )
        self.defect_entries: list[KBEntryV5] = (
            list(defect_entries) if defect_entries is not None else _load_v5_kb_entries("historical_defect_kb.json")
        )
        self._idf: dict[str, float] = {}
        self._doc_counts: dict[str, Counter[str]] = {}
        self._avg_dl: float = 1.0
        self._rebuild_index()

    @property
    def all_entries(self) -> list[KBEntryV5]:
        return self.testing_entries + self.defect_entries

    def _rebuild_index(self) -> None:
        entries = self.all_entries
        n = len(entries)
        self._doc_counts.clear()
        df: Counter[str] = Counter()
        total_len = 0
        for e in entries:
            cnt: Counter[str] = Counter()
            hi = f"{e.title} {e.testing_technique} {' '.join(e.applicable_surfaces)} {' '.join(c.value for c in e.testing_categories)}"
            body = f"{e.category} {' '.join(e.domain_tags)} {e.principle_or_pattern} {e.test_strategy} {e.expected_behavior}"
            for tok in _tokenize(hi, expand_synonyms=False):
                cnt[tok] += 2
            for tok in _tokenize(body, expand_synonyms=False):
                cnt[tok] += 1
            self._doc_counts[e.entry_id] = cnt
            total_len += sum(cnt.values())
            for tok in cnt:
                df[tok] += 1
        self._avg_dl = (total_len / n) if n else 1.0
        self._idf = {tok: math.log(1.0 + (n - f + 0.5) / (f + 0.5)) for tok, f in df.items()}

    def learn_validated_defect(self, record: dict[str, Any]) -> tuple[bool, str]:
        ok, reason = is_confirmable_learned_defect(record)
        if not ok:
            return False, reason
        eid = f"learned_{record.get('intent_id', len(self.defect_entries))}"
        if any(e.entry_id == eid for e in self.defect_entries):
            return False, "already_recorded"
        cat_str = str(record.get("testing_category") or "functional")
        try:
            tcat = TestingCategory(cat_str)
        except Exception:
            tcat = TestingCategory.ERROR_HANDLING
        entry = KBEntryV5(
            entry_id=eid,
            source="learned_history",
            defect_layer="local_validated_memory",
            source_reference=f"Phase3 confirmed verdict ({record.get('run_id', 'local')})",
            title=str(record.get("title") or "Confirmed Application Defect")[:90],
            category="learned_defect",
            testing_categories=[tcat, TestingCategory.ERROR_HANDLING],
            required_capabilities=[],
            testing_technique=str(record.get("technique") or "defect_reproduction"),
            domain_tags=[str(record.get("route") or "/"), str(record.get("functionality_name") or "")],
            principle_or_pattern=str(record.get("oracle_reason") or "Confirmed runtime defect"),
            applicable_surfaces=[str(record.get("functionality_name") or "")],
            test_strategy="Re-verify confirmed defect and probe sibling controls/fields for regression.",
            expected_behavior="Application should handle input/state without reproducing confirmed defect.",
            oracle_checks=[str(record.get("oracle_reason") or "No confirmed defect reproduction")],
            severity_weight=0.95,
        )
        self.defect_entries.append(entry)
        self._rebuild_index()
        return True, eid

    def _bm25_score(self, query_tokens: list[str], entry_id: str) -> tuple[float, list[str]]:
        doc = self._doc_counts.get(entry_id)
        if not doc:
            return 0.0, []
        dl = sum(doc.values())
        k1, b = 1.4, 0.7
        score = 0.0
        matched: list[str] = []
        seen_q: set[str] = set()
        for tok in query_tokens:
            if tok in seen_q:
                continue
            seen_q.add(tok)
            tf = doc.get(tok, 0)
            if tf <= 0:
                continue
            idf = self._idf.get(tok, 0.0)
            score += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * dl / max(1.0, self._avg_dl)))
            matched.append(tok)
        return score, matched[:8]

    def retrieve(
        self,
        ctx: FunctionalityTestContext,
        category: TestingCategory,
        top_k_testing: int = 3,
        top_k_defects: int = 3,
    ) -> tuple[list[RetrievedKBHitV5], list[RetrievedKBHitV5]]:
        """4-stage hybrid retrieval returning (testing_kb_hits, defect_kb_hits)."""
        loc = ctx.local
        rel = ctx.relational
        query_text = " ".join(
            [
                loc.functionality_name,
                loc.functionality_category,
                category.value.replace("_", " "),
                " ".join(loc.route_patterns),
                " ".join(c.label for c in loc.controls[:15]),
                " ".join(e.name for e in loc.entities[:6]),
                " ".join(r.description for r in loc.business_rules[:5]),
                " ".join(rk.description for rk in loc.risks[:4]),
                " ".join(nb.functionality_name for nb in rel.connected_functionalities[:4]),
            ]
        )
        q_tokens = _tokenize(query_text, expand_synonyms=True)

        def _score_pool(pool: list[KBEntryV5], top_k: int) -> list[RetrievedKBHitV5]:
            hits: list[RetrievedKBHitV5] = []
            for entry in pool:
                # Stage 1: Metadata/Category filter
                cat_match = category in entry.testing_categories
                if not cat_match and entry.defect_layer != "local_validated_memory":
                    continue
                # Stage 2: BM25 + synonym similarity
                bm25, matched = self._bm25_score(q_tokens, entry.entry_id)
                # Stage 3: Strict capability matching (specialized capabilities like has_file_input / has_object_id_endpoint MUST be satisfied)
                if entry.required_capabilities:
                    strict_caps = {"has_file_input", "has_object_id_endpoint", "has_api", "has_auth_signals", "has_dialog_trigger", "has_locale_signals"}
                    if any(cap in strict_caps and not loc.capabilities.get(cap, False) for cap in entry.required_capabilities):
                        continue
                    met = sum(1 for cap in entry.required_capabilities if loc.capabilities.get(cap, False))
                    cap_ratio = met / len(entry.required_capabilities)
                    if cap_ratio == 0.0:
                        continue
                else:
                    cap_ratio = 1.0
                # Stage 4: Evidence-based reranking
                norm_sim = min(1.0, bm25 / 12.0)
                layer_boost = 0.25 if entry.defect_layer == "local_validated_memory" else (0.08 if entry.defect_layer == "historical_bug" else 0.0)
                risk_boost = 0.08 if (loc.capabilities.get("has_risks") and entry.source != "testing_kb") else 0.0
                final_score = round(min(1.0, (0.50 * norm_sim + 0.25 * cap_ratio + 0.17 * entry.severity_weight + layer_boost + risk_boost)), 4)
                hits.append(
                    RetrievedKBHitV5(
                        entry=entry,
                        score=final_score,
                        capability_match_ratio=round(cap_ratio, 3),
                        matched_terms=matched,
                    )
                )
            hits.sort(key=lambda h: h.score, reverse=True)
            return hits[:top_k]

        return _score_pool(self.testing_entries, top_k_testing), _score_pool(self.defect_entries, top_k_defects)
