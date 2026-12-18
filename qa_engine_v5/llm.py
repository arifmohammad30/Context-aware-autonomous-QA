from __future__ import annotations

import asyncio
import json
import logging
import os
import pathlib
import re
import time
import urllib.error
import urllib.request
from typing import Any

from .models import LLMInvocationRecord

logger = logging.getLogger("qa_engine_v5.llm")

_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.I)

# Verified live OpenRouter free models ordered by reliability & speed (avoids 20s glm parse_error waste)
_DEFAULT_OPENROUTER_FREE_MODELS = [
    "nvidia/nemotron-3.5-lightning:free",
    "z-ai/glm-5.3:free",
    "google/gemma-4-26b-a4b-it:free",
    "google/gemma-4-31b-it:free",
    "openrouter/free",
]

_DEFAULT_GOOGLE_MODELS = [
    "gemini-flash-lite-latest",
    "gemini-flash-latest",
]


def _load_dotenv_fallback() -> dict[str, str]:
    vals: dict[str, str] = {}
    root = pathlib.Path(__file__).resolve().parent.parent
    # V5 .env takes strict precedence over legacy QA-Engine/.env
    candidates = [root / ".env", root.parent / "QA-Engine" / ".env"]
    for p in candidates:
        if not p.exists():
            continue
        try:
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and v and k not in vals:
                    vals[k] = v
        except Exception:
            pass
    return vals


def parse_json_object(raw_text: str) -> dict[str, Any] | None:
    """Parse JSON safely from plain text, padded responses, or markdown-fenced code blocks."""
    if not raw_text or not isinstance(raw_text, str):
        return None
    text = raw_text.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    for m in _FENCE_RE.finditer(text):
        candidate = m.group(1).strip()
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            continue
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None


class HybridLLMClient:
    """Bounded, auditable JSON-mode LLM client with:
    1) Primary OpenRouter multi-model free-tier fallback (distinguishing upstream model 429 vs daily key 429),
    2) Last-resort Google Gemini free-tier fallback ONLY when all OpenRouter attempts fail/exhaust,
    3) Explicit LLMInvocationRecord accounting and deterministic fallback (never exposes API keys).
    """

    def __init__(self, model: str | None = None, max_requests: int = 6, timeout_s: float = 20.0) -> None:
        dotenv = _load_dotenv_fallback()

        # OpenRouter keys (V5 .env OPENROUTER_API_KEY first, then legacy api/api2 as backup)
        or_keys_raw = [
            os.environ.get("OPENROUTER_API_KEY") or "",
            dotenv.get("OPENROUTER_API_KEY") or "",
            dotenv.get("api") or "",
            dotenv.get("api2") or "",
        ]
        self.openrouter_keys = list(dict.fromkeys(k.strip() for k in or_keys_raw if k.strip()))
        self.google_api_key = (
            os.environ.get("GOOGLE_API_KEY")
            or os.environ.get("GEMINI_API_KEY")
            or dotenv.get("GOOGLE_API_KEY")
            or dotenv.get("GEMINI_API_KEY")
            or ""
        ).strip()
        self.openai_api_key = (os.environ.get("OPENAI_API_KEY") or dotenv.get("OPENAI_API_KEY") or "").strip()

        self.provider = "openrouter" if self.openrouter_keys else ("google" if self.google_api_key else ("openai" if self.openai_api_key else "none"))
        self.api_keys = self.openrouter_keys or ([self.google_api_key] if self.google_api_key else ([self.openai_api_key] if self.openai_api_key else []))

        configured_model = model or os.environ.get("QA_ENGINE_LLM_MODEL") or dotenv.get("QA_ENGINE_LLM_MODEL")
        if configured_model:
            self.candidate_models = list(dict.fromkeys([configured_model] + _DEFAULT_OPENROUTER_FREE_MODELS))
        else:
            self.candidate_models = list(_DEFAULT_OPENROUTER_FREE_MODELS)
        self.model = self.candidate_models[0]

        self.max_requests = max_requests
        self.timeout_s = min(timeout_s, 14.0)
        self.call_budget_s = 24.0
        self.requests_used = 0
        self.exhausted_or_key_slots: set[int] = set()
        self.temporarily_skipped_models: set[str] = set()
        self.google_exhausted: bool = False
        self.invocations: list[LLMInvocationRecord] = []
        self.total_llm_seconds: float = 0.0

    @property
    def enabled(self) -> bool:
        has_or = len(self.exhausted_or_key_slots) < len(self.openrouter_keys)
        has_google = bool(self.google_api_key) and not self.google_exhausted
        has_oa = bool(self.openai_api_key)
        return (has_or or has_google or has_oa) and self.requests_used < self.max_requests

    def _call_openrouter_once(
        self,
        purpose: str,
        key: str,
        key_idx: int,
        mdl: str,
        system_prompt: str,
        user_str: str,
    ) -> tuple[dict[str, Any] | None, LLMInvocationRecord, bool]:
        """Returns (parsed_json, record, should_abandon_key_slot)."""
        t0 = time.perf_counter()
        payload: dict[str, Any] = {
            "model": mdl,
            "temperature": 0.1,
            "max_tokens": 1400,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_str},
            ],
        }
        if "nemotron" in mdl.lower() or "reasoning" in mdl.lower():
            payload["reasoning"] = {"effort": "none"}
        req = urllib.request.Request(
            "https://openrouter.ai/api/v1/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
                "HTTP-Referer": "https://qa-engine-v5.local",
                "X-Title": "QA-Engine-V5",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                raw_body = resp.read().decode("utf-8", errors="replace").strip()
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self.total_llm_seconds += dur_ms / 1000.0
            data = json.loads(raw_body)
            msg = (data.get("choices") or [{}])[0].get("message") or {}
            content = msg.get("content") or ""
            parsed = parse_json_object(content)
            if parsed is not None:
                rec = LLMInvocationRecord(
                    purpose=purpose,
                    provider="openrouter",
                    model=data.get("model") or mdl,
                    key_slot=key_idx + 1,
                    duration_ms=dur_ms,
                    status="succeeded",
                    accepted=False,
                )
                self.invocations.append(rec)
                return parsed, rec, False
            rec = LLMInvocationRecord(
                purpose=purpose,
                provider="openrouter",
                model=mdl,
                key_slot=key_idx + 1,
                duration_ms=dur_ms,
                status="parse_error",
                error_message=f"Non-JSON or empty response ({len(content)} chars)",
            )
            self.invocations.append(rec)
            return None, rec, False
        except urllib.error.HTTPError as he:
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self.total_llm_seconds += dur_ms / 1000.0
            err_snippet = ""
            try:
                err_snippet = he.read().decode("utf-8", errors="replace")[:200]
            except Exception:
                pass
            is_daily_key_limit = he.code == 429 and ("free-models-per-day" in err_snippet or "free_daily_limit" in err_snippet)
            is_auth_err = he.code in (401, 402, 403)
            if is_daily_key_limit or is_auth_err:
                self.exhausted_or_key_slots.add(key_idx)
            elif he.code in (404, 429):
                self.temporarily_skipped_models.add(mdl)
            rec = LLMInvocationRecord(
                purpose=purpose,
                provider="openrouter",
                model=mdl,
                key_slot=key_idx + 1,
                duration_ms=dur_ms,
                status="rate_limited" if he.code == 429 else "http_error",
                error_message=f"HTTP {he.code}: {err_snippet}",
            )
            self.invocations.append(rec)
            logger.warning("OpenRouter %s (%s, slot=%d): HTTP %d", purpose, mdl, key_idx + 1, he.code)
            return None, rec, (is_daily_key_limit or is_auth_err)
        except Exception as exc:
            dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            self.total_llm_seconds += dur_ms / 1000.0
            is_to = isinstance(exc, TimeoutError) or "timed out" in str(exc).lower()
            rec = LLMInvocationRecord(
                purpose=purpose,
                provider="openrouter",
                model=mdl,
                key_slot=key_idx + 1,
                duration_ms=dur_ms,
                status="timeout" if is_to else "error",
                error_message=str(exc)[:180],
            )
            self.invocations.append(rec)
            return None, rec, False

    def _call_google_fallback(
        self,
        purpose: str,
        system_prompt: str,
        user_str: str,
    ) -> tuple[dict[str, Any] | None, LLMInvocationRecord | None]:
        """Last-resort Google Gemini free-tier fallback — called ONLY when OpenRouter fails/exhausts."""
        if not self.google_api_key or self.google_exhausted:
            return None, None
        last_rec: LLMInvocationRecord | None = None
        for g_mdl in _DEFAULT_GOOGLE_MODELS:
            t0 = time.perf_counter()
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{g_mdl}:generateContent"
            payload = {
                "systemInstruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_str}]}],
                "generationConfig": {"temperature": 0.1, "maxOutputTokens": 1200, "responseMimeType": "application/json"},
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.google_api_key,
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                self.total_llm_seconds += dur_ms / 1000.0
                parts = (((data.get("candidates") or [{}])[0]).get("content") or {}).get("parts") or []
                content = "".join(str(p.get("text") or "") for p in parts)
                parsed = parse_json_object(content)
                if parsed is not None:
                    rec = LLMInvocationRecord(
                        purpose=purpose,
                        provider="google_fallback",
                        model=g_mdl,
                        key_slot=1,
                        duration_ms=dur_ms,
                        status="succeeded",
                        accepted=False,
                    )
                    self.invocations.append(rec)
                    return parsed, rec
                rec = LLMInvocationRecord(
                    purpose=purpose,
                    provider="google_fallback",
                    model=g_mdl,
                    key_slot=1,
                    duration_ms=dur_ms,
                    status="parse_error",
                    error_message=f"Could not parse JSON ({len(content)} chars)",
                )
                self.invocations.append(rec)
                last_rec = rec
            except urllib.error.HTTPError as he:
                dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                self.total_llm_seconds += dur_ms / 1000.0
                err_snippet = ""
                try:
                    err_snippet = he.read().decode("utf-8", errors="replace")[:180]
                except Exception:
                    pass
                if he.code in (429, 403):
                    self.google_exhausted = True
                rec = LLMInvocationRecord(
                    purpose=purpose,
                    provider="google_fallback",
                    model=g_mdl,
                    key_slot=1,
                    duration_ms=dur_ms,
                    status="rate_limited" if he.code == 429 else "http_error",
                    error_message=f"HTTP {he.code}: {err_snippet}",
                )
                self.invocations.append(rec)
                last_rec = rec
                if he.code in (429, 403):
                    break
            except Exception as exc:
                dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                self.total_llm_seconds += dur_ms / 1000.0
                rec = LLMInvocationRecord(
                    purpose=purpose,
                    provider="google_fallback",
                    model=g_mdl,
                    key_slot=1,
                    duration_ms=dur_ms,
                    status="timeout" if "timed out" in str(exc).lower() else "error",
                    error_message=str(exc)[:180],
                )
                self.invocations.append(rec)
                last_rec = rec
        return None, last_rec

    def _call_sync(
        self,
        purpose: str,
        system_prompt: str,
        user_payload: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, LLMInvocationRecord | None]:
        if not self.enabled:
            return None, None
        self.requests_used += 1
        user_str = json.dumps(user_payload, ensure_ascii=False)[:9500]
        last_rec: LLMInvocationRecord | None = None

        # Tier 1: OpenRouter across active keys and live free models (bounded by self.call_budget_s)
        call_deadline = time.perf_counter() + self.call_budget_s
        for key_idx, key in enumerate(self.openrouter_keys[:2]):
            if key_idx in self.exhausted_or_key_slots or time.perf_counter() >= call_deadline:
                continue
            for mdl in self.candidate_models:
                if mdl in self.temporarily_skipped_models or time.perf_counter() >= call_deadline:
                    continue
                parsed, rec, abandon_key = self._call_openrouter_once(purpose, key, key_idx, mdl, system_prompt, user_str)
                last_rec = rec
                if parsed is not None:
                    return parsed, rec
                if abandon_key:
                    break

        # Tier 2: Last-resort Google Gemini free-tier fallback ONLY when all OpenRouter attempts failed
        if self.google_api_key and not self.google_exhausted:
            parsed, g_rec = self._call_google_fallback(purpose, system_prompt, user_str)
            if parsed is not None:
                return parsed, g_rec
            if g_rec is not None:
                last_rec = g_rec

        return None, last_rec

    async def suggest_form_payload(
        self,
        form_title: str,
        fields: list[dict[str, Any]],
        validation_errors: list[str],
    ) -> dict[str, str] | None:
        if not self.enabled:
            return None
        sys_p = (
            "You generate valid, realistic non-destructive test inputs for an HTML form. "
            "Given form fields, constraints, and prior validation errors, return ONLY a raw JSON object "
            "mapping each field label to a valid string value that satisfies all constraints."
        )
        res, rec = await asyncio.to_thread(
            self._call_sync,
            "form_payload_correction",
            sys_p,
            {"form": form_title, "fields": fields, "previous_errors": validation_errors},
        )
        if isinstance(res, dict):
            valid_labels = {str(f.get("label")) for f in fields if f.get("label")}
            filtered = {str(k): str(v) for k, v in res.items() if str(k) in valid_labels and v is not None}
            if rec is not None:
                if filtered:
                    rec.accepted = True
                    rec.changes_applied = [f"suggested_values_for:{','.join(sorted(filtered.keys()))}"]
                else:
                    rec.status = "schema_rejected"
                    rec.rejected_reason = "no_matching_field_labels"
            return filtered or None
        return None

    async def synthesize_post_crawl_model(
        self, digest: dict[str, Any]
    ) -> tuple[dict[str, Any] | None, LLMInvocationRecord | None]:
        if not self.enabled:
            return None, None
        sys_p = (
            "You are a software QA architecture analyst. Given observed routes, headings, functionalities, "
            "entities, business rules, and workflows from a live web crawl, return ONLY a valid JSON object "
            "with keys: 'domain' (short snake_case), 'summary' (1 concise factual sentence describing ONLY observed routes/features), "
            "'functionality_renames' (map functionality_id -> concise semantic name), "
            "'entity_renames' (map old_entity_name -> clean_PascalCase_name), "
            "'workflow_names' (map workflow_id -> concise goal-oriented workflow name), and "
            "'inferred_relationships' (list of {source, target, relation} ONLY when directly supported by shared routes/forms/APIs; otherwise return []). "
            "Do NOT invent entities, routes, features, or forced relationships not grounded in the input."
        )
        return await asyncio.to_thread(self._call_sync, "post_crawl_semantic_synthesis", sys_p, digest)
