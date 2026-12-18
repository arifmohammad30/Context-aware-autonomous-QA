"""Phase 3 Batch 2 tests: Controlled fault-injection fixtures, 7-level oracles, differential signals & 2/2 confirmation."""

from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

from qa_engine_v5.browser import BrowserSessionV5
from qa_engine_v5.models import ApplicationModelV5, LocatorSpec, PageTemplate
from qa_engine_v5.phase2.models import OracleLevel, OracleSpecV5, TestingCategory, TestIntentV5, TestStepV5
from qa_engine_v5.phase3 import (
    Phase3ConfigV5,
    Phase3StepRunnerV5,
    RuntimeDOMSnapshot,
    RuntimeObservationBundle,
    classify_runtime_errors,
    execute_and_validate_intent,
)


def _make_model(base_url: str) -> ApplicationModelV5:
    return ApplicationModelV5(
        target_url=base_url,
        mode="deterministic",
        templates=[
            PageTemplate(template_id="t1", route_pattern="/", representative_url=f"{base_url}/", landmark_signature="main"),
            PageTemplate(template_id="t2", route_pattern="/login-bypass", representative_url=f"{base_url}/login-bypass", landmark_signature="main"),
            PageTemplate(template_id="t3", route_pattern="/xss", representative_url=f"{base_url}/xss", landmark_signature="main"),
            PageTemplate(template_id="t4", route_pattern="/sort-bug", representative_url=f"{base_url}/sort-bug", landmark_signature="main"),
            PageTemplate(template_id="t5", route_pattern="/client-val", representative_url=f"{base_url}/client-val", landmark_signature="main"),
            PageTemplate(template_id="t6", route_pattern="/static-banner", representative_url=f"{base_url}/static-banner", landmark_signature="main"),
        ],
    )


_FLAKY_COUNTER = {"hits": 0}


class _FaultFixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/api/crash500":
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"Internal Server Crash"}')
            return
        if self.path == "/api/flaky500":
            _FLAKY_COUNTER["hits"] += 1
            if _FLAKY_COUNTER["hits"] == 1:
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"error":"Transient 500"}')
            else:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true}')
            return
        if self.path == "/dashboard":
            self._html("<h1>Dashboard</h1><button>Logout</button>")
            return
        if self.path == "/login-bypass":
            self._html(
                '<form onsubmit="event.preventDefault(); window.location.href=\'/dashboard\';">'
                '<input data-testid="u" type="text"/><input data-testid="p" type="password"/>'
                '<button data-testid="go" type="submit">Login</button></form>'
            )
            return
        if self.path == "/xss":
            self._html(
                '<input data-testid="q" type="text"/>'
                '<button data-testid="go" onclick="document.getElementById(\'out\').innerHTML=\'<img src=x onerror=alert(1) data-qa=qa_probe>\';">Search</button>'
                '<div id="out"></div>'
            )
            return
        if self.path == "/sort-bug":
            self._html(
                '<button data-testid="sort" onclick="document.getElementById(\'list\').innerHTML=\'<div class=product-item><h2>B</h2><span>$30.00</span></div><div class=product-item><h2>A</h2><span>$10.00</span></div><div class=product-item><h2>C</h2><span>$20.00</span></div>\';">Sort Price</button>'
                '<div id="list"><div class="product-item"><h2>A</h2><span>$10.00</span></div></div>'
            )
            return
        if self.path == "/client-val":
            self._html(
                '<form onsubmit="event.preventDefault(); document.getElementById(\'err\').textContent=\'Username is required\';">'
                '<input data-testid="u" type="text"/><button data-testid="go" type="submit">Submit</button>'
                '<div id="err" role="alert"></div></form>'
            )
            return
        if self.path == "/static-banner":
            self._html(
                '<div class="alert">This site uses cookies.</div>'
                '<form onsubmit="event.preventDefault();">'
                '<input data-testid="u" type="text"/><button data-testid="go" type="submit">Submit</button></form>'
            )
            return
        # Default root page with 500 trigger, JS TypeError trigger, and flaky 500 trigger
        self._html(
            '<button data-testid="btn-500" onclick="fetch(\'/api/crash500\')">Trigger 500</button>'
            '<button data-testid="btn-js" onclick="const x = null; x.boom();">Trigger JS</button>'
            '<button data-testid="btn-flaky" onclick="fetch(\'/api/flaky500\')">Trigger Flaky</button>'
        )

    def _html(self, body: str) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(f"<!doctype html><html><body><main>{body}</main></body></html>".encode("utf-8"))

    def log_message(self, format: str, *args: object) -> None:
        return


def test_environmental_error_filter_separates_cdn_and_recovery_probes() -> None:
    intent = TestIntentV5(
        scenario_signature="sig_env",
        title="Negative login",
        functionality_id="fn_1",
        functionality_name="login",
        testing_category=TestingCategory.AUTHENTICATION,
        generation_source="deterministic",
        technique="Negative Auth",
        target_route="/login",
        oracles=[
            OracleSpecV5(
                oracle_level=OracleLevel.EXPLICIT_REQUIREMENT,
                description="Reject invalid login",
                check_kind="auth_rejection",
                expected_signal="401 or error",
            )
        ],
    )
    obs = RuntimeObservationBundle(
        intent_id=intent.intent_id,
        intent_title=intent.title,
        testing_category="authentication",
        target_route="/login",
        runner_status="completed",
        before_snapshot=RuntimeDOMSnapshot(url="http://example.com/login"),
        after_snapshot=RuntimeDOMSnapshot(url="http://example.com/login"),
        console_errors=[
            "Failed to load resource: net::ERR_BLOCKED_BY_CLIENT",
            "Failed to load resource: the server responded with a status of 401 (Unauthorized)",
            "Warning: ReactDOM.render is deprecated",
        ],
        recovery_probe_console_errors=["Failed to load resource: the server responded with a status of 404"],
    )
    real, expected_auth, env = classify_runtime_errors(obs, intent)
    assert real == []
    assert len(expected_auth) == 1
    assert len(env) >= 2


def test_controlled_fault_fixtures_and_2of2_confirmation() -> None:
    _FLAKY_COUNTER["hits"] = 0
    server = HTTPServer(("127.0.0.1", 0), _FaultFixtureHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"

    async def _run_all() -> None:
        model = _make_model(base_url)
        cfg = Phase3ConfigV5(headless=True, settle_ms=150, max_confirmation_replays=1)
        runner = Phase3StepRunnerV5(model, cfg)
        session = BrowserSessionV5(base_url, headless=True)
        await session.start()
        try:
            # 1. Reproducible HTTP 500 -> 2/2 validated_defect
            i500 = TestIntentV5(
                scenario_signature="f_500",
                title="Trigger reproducible 500",
                functionality_id="fn_1",
                functionality_name="api",
                testing_category=TestingCategory.ERROR_HANDLING,
                generation_source="deterministic",
                technique="500 check",
                target_route="/",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/"),
                    TestStepV5(step_index=2, action="click", control_label="Trigger 500", locators=[LocatorSpec(strategy="testid", value="btn-500")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.TECHNICAL_HEALTH, description="No 5xx", check_kind="no_5xx_network_errors", expected_signal="0 5xx")],
                verification_mode="exploratory_only",
            )
            r500 = await execute_and_validate_intent(runner, session, i500, "p2_test", cfg)
            assert r500.verdict == "validated_defect"
            assert r500.confirmation.attempted is True and r500.confirmation.reproduced is True
            assert r500.observation.budget.confirmation_replays == 1

            # 2. Reproducible JS TypeError -> 2/2 validated_defect
            ijs = TestIntentV5(
                scenario_signature="f_js",
                title="Trigger reproducible JS TypeError",
                functionality_id="fn_1",
                functionality_name="ui",
                testing_category=TestingCategory.FUNCTIONAL,
                generation_source="deterministic",
                technique="JS crash",
                target_route="/",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/"),
                    TestStepV5(step_index=2, action="click", control_label="Trigger JS", locators=[LocatorSpec(strategy="testid", value="btn-js")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.TECHNICAL_HEALTH, description="No JS errors", check_kind="no_new_console_errors", expected_signal="0 errors")],
                verification_mode="exploratory_only",
            )
            rjs = await execute_and_validate_intent(runner, session, ijs, "p2_test", cfg)
            assert rjs.verdict == "validated_defect"
            assert rjs.confirmation.reproduced is True

            # 3. Flaky 1/2 HTTP 500 -> downgraded to potential_defect (reproduced=False)
            iflaky = TestIntentV5(
                scenario_signature="f_flaky",
                title="Trigger flaky 500",
                functionality_id="fn_1",
                functionality_name="api",
                testing_category=TestingCategory.ERROR_HANDLING,
                generation_source="deterministic",
                technique="Flaky check",
                target_route="/",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/"),
                    TestStepV5(step_index=2, action="click", control_label="Trigger Flaky", locators=[LocatorSpec(strategy="testid", value="btn-flaky")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.TECHNICAL_HEALTH, description="No 5xx", check_kind="no_5xx_network_errors", expected_signal="0 5xx")],
                verification_mode="exploratory_only",
            )
            rflaky = await execute_and_validate_intent(runner, session, iflaky, "p2_test", cfg)
            assert rflaky.verdict == "potential_defect"
            assert rflaky.confirmation.attempted is True and rflaky.confirmation.reproduced is False

            # 4. Reproducible Auth Bypass -> 2/2 validated_defect
            iauth = TestIntentV5(
                scenario_signature="f_auth",
                title="Reject invalid credentials",
                functionality_id="fn_2",
                functionality_name="login",
                testing_category=TestingCategory.AUTHENTICATION,
                generation_source="deterministic",
                technique="Negative Auth",
                target_route="/login-bypass",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/login-bypass"),
                    TestStepV5(step_index=2, action="fill", control_label="Username", input_value="bad", locators=[LocatorSpec(strategy="testid", value="u")]),
                    TestStepV5(step_index=3, action="fill", control_label="Password", input_value="wrong", locators=[LocatorSpec(strategy="testid", value="p")]),
                    TestStepV5(step_index=4, action="submit", control_label="Login", locators=[LocatorSpec(strategy="testid", value="go")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.EXPLICIT_REQUIREMENT, description="Must reject", check_kind="auth_rejection", expected_signal="Auth error")],
            )
            rauth = await execute_and_validate_intent(runner, session, iauth, "p2_test", cfg)
            assert rauth.verdict == "validated_defect"
            assert rauth.confirmation.reproduced is True

            # 5. Reproducible DOM XSS -> 2/2 validated_defect
            ixss = TestIntentV5(
                scenario_signature="f_xss",
                title="Output encoding XSS check",
                functionality_id="fn_3",
                functionality_name="search",
                testing_category=TestingCategory.SECURITY,
                generation_source="knowledge_driven",
                technique="Benign XSS probe",
                target_route="/xss",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/xss"),
                    TestStepV5(step_index=2, action="fill", control_label="Query", input_value="qa_probe", locators=[LocatorSpec(strategy="testid", value="q")]),
                    TestStepV5(step_index=3, action="click", control_label="Search", locators=[LocatorSpec(strategy="testid", value="go")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.INVARIANT, description="No XSS", check_kind="no_xss_execution_escaped_output", expected_signal="0 injected")],
            )
            rxss = await execute_and_validate_intent(runner, session, ixss, "p2_test", cfg)
            assert rxss.verdict == "validated_defect"
            assert rxss.confirmation.reproduced is True

            # 6. Reproducible Sort-Order Monotonicity bug -> 2/2 validated_defect
            isort = TestIntentV5(
                scenario_signature="f_sort",
                title="Sort price monotonicity",
                functionality_id="fn_4",
                functionality_name="catalog",
                testing_category=TestingCategory.BUSINESS_LOGIC,
                generation_source="deterministic",
                technique="Metamorphic Sort",
                target_route="/sort-bug",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/sort-bug"),
                    TestStepV5(step_index=2, action="click", control_label="Sort Price", locators=[LocatorSpec(strategy="testid", value="sort")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.METAMORPHIC_RELATION, description="Monotonic prices", check_kind="sort_order_monotonicity", expected_signal="Sorted")],
            )
            rsort = await execute_and_validate_intent(runner, session, isort, "p2_test", cfg)
            assert rsort.verdict == "validated_defect"
            assert rsort.confirmation.reproduced is True

            # 7. Client-side validation (0 HTTP calls, new error) -> passed
            icv = TestIntentV5(
                scenario_signature="f_cv",
                title="Client-side empty validation",
                functionality_id="fn_5",
                functionality_name="form",
                testing_category=TestingCategory.INPUT_VALIDATION,
                generation_source="deterministic",
                technique="Empty BVA",
                target_route="/client-val",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/client-val"),
                    TestStepV5(step_index=2, action="submit", control_label="Submit", locators=[LocatorSpec(strategy="testid", value="go")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.EXPLICIT_REQUIREMENT, description="Reject empty", check_kind="validation_or_auth_rejection", expected_signal="Validation UI")],
            )
            rcv = await execute_and_validate_intent(runner, session, icv, "p2_test", cfg)
            assert rcv.verdict == "passed"
            assert len(rcv.observation.api_exchanges) == 0

            # 8. Pre-existing static cookie banner MUST NOT falsely pass empty validation -> inconclusive!
            istatic = TestIntentV5(
                scenario_signature="f_static",
                title="Static banner must not pass validation",
                functionality_id="fn_6",
                functionality_name="form",
                testing_category=TestingCategory.INPUT_VALIDATION,
                generation_source="deterministic",
                technique="Empty BVA",
                target_route="/static-banner",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/static-banner"),
                    TestStepV5(step_index=2, action="submit", control_label="Submit", locators=[LocatorSpec(strategy="testid", value="go")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.EXPLICIT_REQUIREMENT, description="Reject empty", check_kind="validation_or_auth_rejection", expected_signal="New validation UI")],
            )
            rstatic = await execute_and_validate_intent(runner, session, istatic, "p2_test", cfg)
            assert rstatic.verdict == "inconclusive"
        finally:
            await session.close()

    try:
        asyncio.run(_run_all())
    finally:
        server.shutdown()
