from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any
from urllib.parse import urlparse

from playwright.async_api import Browser, BrowserContext, Dialog, Page, Playwright, Request, Response, async_playwright

from .models import ApiExchange

_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_HEX_RE = re.compile(r"^[0-9a-fA-F]{16,}$")
_NUM_RE = re.compile(r"^\d+$")
_MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def origin_of(url: str) -> str:
    p = urlparse(url)
    if not p.scheme or not p.netloc:
        return ""
    return f"{p.scheme.lower()}://{p.netloc.lower()}"


def parameterize_endpoint(url: str) -> str:
    p = urlparse(url)
    segs = [s for s in p.path.split("/") if s]
    out: list[str] = []
    for s in segs:
        if _NUM_RE.match(s) or _UUID_RE.match(s) or _HEX_RE.match(s):
            out.append("{id}")
        else:
            out.append(s)
    path = "/" + "/".join(out)
    if p.query:
        q_keys = sorted({part.split("=")[0] for part in p.query.split("&") if part})
        if q_keys:
            return f"{path}?{'&'.join(f'{k}=*' for k in q_keys[:4])}"
    return path


def infer_json_schema(payload: Any, prefix: str = "", depth: int = 0) -> tuple[dict[str, str], str]:
    """Extract clean flat field -> type schema from JSON objects or arrays of objects."""
    if payload is None:
        return {}, "empty"
    if isinstance(payload, list):
        if not payload:
            return {}, "array"
        first = payload[0]
        if isinstance(first, dict):
            sub, _ = infer_json_schema(first, prefix=prefix, depth=depth + 1)
            return sub, "array"
        return {prefix or "items": f"array<{type(first).__name__}>"}, "array"
    if isinstance(payload, dict):
        schema: dict[str, str] = {}
        if depth > 2:
            return schema, "object"
        for k, v in list(payload.items())[:24]:
            key = f"{prefix}.{k}" if prefix else str(k)
            if v is None:
                schema[key] = "null"
            elif isinstance(v, bool):
                schema[key] = "boolean"
            elif isinstance(v, int):
                schema[key] = "integer"
            elif isinstance(v, float):
                schema[key] = "number"
            elif isinstance(v, str):
                if re.match(r"^\d{4}-\d{2}-\d{2}", v):
                    schema[key] = "datetime"
                elif "@" in v and "." in v:
                    schema[key] = "email"
                else:
                    schema[key] = "string"
            elif isinstance(v, list):
                if v and isinstance(v[0], dict):
                    sub, _ = infer_json_schema(v[0], prefix=key, depth=depth + 1)
                    schema.update(sub)
                else:
                    schema[key] = "array"
            elif isinstance(v, dict):
                sub, _ = infer_json_schema(v, prefix=key, depth=depth + 1)
                if sub:
                    schema.update(sub)
                else:
                    schema[key] = "object"
        return schema, "object"
    return {}, "primitive"


def extract_error_messages(payload: Any) -> tuple[str | None, list[str]]:
    """Extract human-readable error/validation messages from 4xx/5xx JSON bodies."""
    if not isinstance(payload, (dict, list)):
        return None, []
    msgs: list[str] = []
    primary: str | None = None
    if isinstance(payload, dict):
        for k in ("error", "message", "detail", "title", "msg"):
            val = payload.get(k)
            if isinstance(val, str) and val.strip():
                primary = primary or val.strip()[:220]
                msgs.append(val.strip()[:220])
        for k in ("errors", "validation_errors", "fieldErrors", "details"):
            val = payload.get(k)
            if isinstance(val, list):
                for item in val[:8]:
                    if isinstance(item, str) and item.strip():
                        msgs.append(item.strip()[:220])
                    elif isinstance(item, dict):
                        txt = item.get("message") or item.get("msg") or item.get("detail")
                        fld = item.get("field") or item.get("loc")
                        if txt:
                            msgs.append(f"{fld}: {txt}"[:220] if fld else str(txt)[:220])
            elif isinstance(val, dict):
                for fk, fv in list(val.items())[:8]:
                    msgs.append(f"{fk}: {fv}"[:220])
    elif isinstance(payload, list):
        for item in payload[:6]:
            if isinstance(item, str) and item.strip():
                msgs.append(item.strip()[:220])
    dedup = list(dict.fromkeys(m for m in msgs if m))
    return primary or (dedup[0] if dedup else None), dedup


class BrowserSessionV5:
    """Origin-sandboxed Playwright session with full API schema capture and clean state snapshots."""

    def __init__(self, target_url: str, headless: bool = True) -> None:
        self.target_url = target_url
        self.allowed_origin = origin_of(target_url)
        self.headless = headless
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self.context: BrowserContext | None = None
        self.page: Page | None = None

        self._window_exchanges: list[ApiExchange] = []
        self._window_console_errors: list[str] = []
        self._window_dialogs: list[str] = []
        self._req_start: dict[int, float] = {}
        self._pending_tasks: list[asyncio.Task[Any]] = []
        self.external_blocks: list[str] = []

    async def start(self) -> None:
        self._pw = await async_playwright().start()
        self._browser = await self._pw.chromium.launch(headless=self.headless)
        await self._new_context()

    async def _new_context(self, storage_state: dict[str, Any] | None = None) -> None:
        assert self._browser is not None
        if self.context is not None:
            try:
                await self.context.close()
            except Exception:
                pass
        kwargs: dict[str, Any] = {"viewport": {"width": 1366, "height": 840}, "ignore_https_errors": True}
        if storage_state:
            kwargs["storage_state"] = storage_state
        self.context = await self._browser.new_context(**kwargs)
        self.page = await self.context.new_page()
        self._attach_listeners(self.page)

    def _attach_listeners(self, page: Page) -> None:
        async def _route_guard(route) -> None:
            req = route.request
            if req.is_navigation_request() and req.frame == page.main_frame:
                req_origin = origin_of(req.url)
                if req_origin and req_origin != self.allowed_origin:
                    self.external_blocks.append(req.url)
                    await route.abort("blockedbyclient")
                    return
            await route.continue_()

        async def _on_dialog(dialog: Dialog) -> None:
            msg = f"{dialog.type}: {dialog.message[:140]}"
            self._window_dialogs.append(msg)
            try:
                if dialog.type == "prompt":
                    await dialog.accept("qa_input")
                else:
                    await dialog.accept()
            except Exception:
                pass

        def _on_console(msg) -> None:
            if msg.type == "error":
                txt = (msg.text or "").strip()
                if txt:
                    self._window_console_errors.append(txt[:240])

        def _on_pageerror(err) -> None:
            txt = str(err).strip()
            if txt:
                self._window_console_errors.append(f"pageerror: {txt[:240]}")

        def _on_request(req: Request) -> None:
            if req.resource_type in ("xhr", "fetch"):
                self._req_start[id(req)] = time.perf_counter()

        def _on_response(resp: Response) -> None:
            req = resp.request
            if req.resource_type not in ("xhr", "fetch"):
                return
            if origin_of(resp.url) != self.allowed_origin:
                return
            task = asyncio.create_task(self._record_api_exchange(req, resp))
            self._pending_tasks.append(task)

        asyncio.create_task(page.route("**/*", _route_guard))
        page.on("dialog", lambda d: asyncio.create_task(_on_dialog(d)))
        page.on("console", _on_console)
        page.on("pageerror", _on_pageerror)
        page.on("request", _on_request)
        page.on("response", _on_response)

    async def _record_api_exchange(self, req: Request, resp: Response) -> None:
        t0 = self._req_start.pop(id(req), None)
        dur_ms = round((time.perf_counter() - t0) * 1000.0, 2) if t0 else 0.0
        method = req.method.upper()
        req_schema: dict[str, str] = {}
        resp_schema: dict[str, str] = {}
        root_kind: str = "empty"
        err_msg: str | None = None
        val_errs: list[str] = []

        try:
            post_data = req.post_data
            if post_data and post_data.strip().startswith(("{", "[")):
                req_json = json.loads(post_data)
                req_schema, _ = infer_json_schema(req_json)
        except Exception:
            pass

        try:
            ctype = (resp.headers.get("content-type") or "").lower()
            if "json" in ctype:
                body_txt = await resp.text()
                if body_txt and len(body_txt) <= 200_000:
                    resp_json = json.loads(body_txt)
                    resp_schema, root_kind = infer_json_schema(resp_json)
                    if resp.status >= 400:
                        err_msg, val_errs = extract_error_messages(resp_json)
        except Exception:
            pass

        self._window_exchanges.append(
            ApiExchange(
                method=method,
                raw_url=resp.url,
                endpoint_pattern=parameterize_endpoint(resp.url),
                status_code=resp.status,
                is_mutating=method in _MUTATING_METHODS,
                request_schema=req_schema,
                response_schema=resp_schema,
                response_root_kind=root_kind,  # type: ignore[arg-type]
                error_message=err_msg,
                validation_errors=val_errs,
                duration_ms=dur_ms,
            )
        )

    def begin_window(self) -> None:
        self._window_exchanges = []
        self._window_console_errors = []
        self._window_dialogs = []
        self._pending_tasks = []

    async def end_window(self, settle_ms: int = 350) -> tuple[list[ApiExchange], list[str], list[str]]:
        if settle_ms > 0:
            await asyncio.sleep(settle_ms / 1000.0)
        if self._pending_tasks:
            await asyncio.gather(*self._pending_tasks, return_exceptions=True)
            self._pending_tasks = []
        return (
            list(self._window_exchanges),
            list(dict.fromkeys(self._window_console_errors)),
            list(self._window_dialogs),
        )

    async def goto(self, url: str, timeout_ms: int = 12000) -> bool:
        assert self.page is not None
        try:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                await self.page.wait_for_load_state("networkidle", timeout=2500)
            except Exception:
                pass
            return True
        except Exception:
            return False

    async def capture_snapshot(self) -> dict[str, Any]:
        assert self.context is not None and self.page is not None
        storage = await self.context.storage_state()
        try:
            sess = await self.page.evaluate(
                "() => { const o = {}; for (let i = 0; i < sessionStorage.length; i++) { const k = sessionStorage.key(i); o[k] = sessionStorage.getItem(k); } return o; }"
            )
        except Exception:
            sess = {}
        return {"url": self.page.url, "storage_state": storage, "session_storage": sess}

    async def restore_snapshot(self, snapshot: dict[str, Any]) -> bool:
        storage = snapshot.get("storage_state")
        await self._new_context(storage_state=storage)
        ok = await self.goto(snapshot["url"])
        sess = snapshot.get("session_storage") or {}
        if ok and sess and self.page is not None:
            try:
                await self.page.evaluate(
                    "(entries) => { for (const [k, v] of Object.entries(entries)) sessionStorage.setItem(k, v); }",
                    sess,
                )
            except Exception:
                pass
        return ok

    async def close(self) -> None:
        if self.context is not None:
            try:
                await self.context.close()
            except Exception:
                pass
        if self._browser is not None:
            try:
                await self._browser.close()
            except Exception:
                pass
        if self._pw is not None:
            try:
                await self._pw.stop()
            except Exception:
                pass
