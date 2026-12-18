"""Unit and Playwright regression tests for Phase 3 Batch 1 (models + deterministic step runner)."""

from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

import pytest

from qa_engine_v5.models import (
    ActionType,
    ApplicationModelV5,
    BehavioralSubState,
    CausalTransition,
    ControlNode,
    LocatorSpec,
    PageTemplate,
)
from qa_engine_v5.phase2.models import OracleLevel, OracleSpecV5, TestingCategory, TestIntentV5, TestStepV5
from qa_engine_v5.phase3 import (
    Phase3ConfigV5,
    Phase3StepRunnerV5,
    resolve_target_url,
    sanitize_input_value,
)


def _dummy_model(base_url: str = "http://127.0.0.1:9999") -> ApplicationModelV5:
    return ApplicationModelV5(
        target_url=base_url,
        mode="deterministic",
        templates=[
            PageTemplate(
                template_id="tpl_home",
                route_pattern="/",
                representative_url=f"{base_url}/",
                landmark_signature="main",
            ),
            PageTemplate(
                template_id="tpl_item",
                route_pattern="/item?id=*",
                representative_url=f"{base_url}/item?id=42",
                landmark_signature="main",
            ),
        ],
        substates=[
            BehavioralSubState(
                substate_id="sub_home",
                template_id="tpl_home",
                route_pattern="/",
                representative_url=f"{base_url}/",
                depth=0,
            ),
            BehavioralSubState(
                substate_id="sub_detail",
                template_id="tpl_detail",
                route_pattern="/product/{id}",
                representative_url="",
                depth=1,
            ),
        ],
        controls=[
            ControlNode(
                control_id="ctl_open_detail",
                canonical_key="open_detail",
                label="View Product",
                role="link",
                tag="a",
                action_type=ActionType.CLICK,
                locators=[LocatorSpec(strategy="testid", value="open-detail")],
            )
        ],
        transitions=[
            CausalTransition(
                from_substate_id="sub_home",
                to_substate_id="sub_detail",
                control_id="ctl_open_detail",
                control_label="View Product",
                action_type=ActionType.CLICK,
            )
        ],
    )


def test_sanitize_input_value_masks_passwords_and_credentials() -> None:
    val, red = sanitize_input_value("MySecret123!", control_label="Password", input_type="password")
    assert val == "***REDACTED***" and red is True

    val2, red2 = sanitize_input_value("", control_label="Password", input_type="password")
    assert val2 == "" and red2 is False

    val3, red3 = sanitize_input_value(
        "prefix_secret_sauce_suffix",
        control_label="Search",
        auth_credentials={"username": "standard_user", "password": "secret_sauce"},
    )
    assert val3 == "***REDACTED***" and red3 is True

    val4, red4 = sanitize_input_value("normal query", control_label="Search", input_type="text")
    assert val4 == "normal query" and red4 is False


def test_resolve_target_url_grounded_only() -> None:
    model = _dummy_model("http://127.0.0.1:9999")

    # 1. Parameterized route resolved from grounded PageTemplate.representative_url
    url, note, path = resolve_target_url(model, "/item?id=*")
    assert url == "http://127.0.0.1:9999/item?id=42"
    assert "grounded_template" in note
    assert path == []

    # 2. Parameterized route without concrete URL resolves via grounded CausalTransition BFS
    url2, note2, path2 = resolve_target_url(model, "/product/{id}")
    assert url2 == "http://127.0.0.1:9999"
    assert path2 == ["ctl_open_detail"]

    # 3. Ungrounded parameterized route is NEVER invented
    url3, note3, path3 = resolve_target_url(model, "/orders/{id}/invoice")
    assert url3 is None
    assert "ungrounded_parameterized_route" in note3
    assert path3 == []

    # 4. Unauthorized cross-origin URL is rejected
    url4, note4, _ = resolve_target_url(model, "https://evil.example.com/phish")
    assert url4 is None
    assert "unauthorized_origin" in note4


def test_policy_prerequisite_and_empty_plan_gates() -> None:
    model = _dummy_model("http://127.0.0.1:9999")
    runner = Phase3StepRunnerV5(model, Phase3ConfigV5(allow_active_security=False, auth_credentials=None))

    sec_intent = TestIntentV5(
        scenario_signature="sig_sec",
        title="Active security probe",
        functionality_id="fn_1",
        functionality_name="admin",
        testing_category=TestingCategory.SECURITY,
        generation_source="knowledge_driven",
        technique="Active AuthZ Probe",
        target_route="/",
        security_authorization="requires_explicit_authorization",
        steps=[TestStepV5(step_index=1, action="navigate", target_route="/")],
    )
    obs_sec = asyncio.run(runner.execute_intent(sec_intent))
    assert obs_sec.runner_status == "blocked"
    assert obs_sec.failure_class == "policy_blocked"

    auth_intent = TestIntentV5(
        scenario_signature="sig_auth",
        title="Authenticated cart check",
        functionality_id="fn_2",
        functionality_name="cart",
        testing_category=TestingCategory.DATA_INTEGRITY,
        generation_source="deterministic",
        technique="Cart check",
        target_route="/",
        preconditions=["authenticated_session"],
        steps=[TestStepV5(step_index=1, action="navigate", target_route="/")],
    )
    obs_auth = asyncio.run(runner.execute_intent(auth_intent))
    assert obs_auth.runner_status == "blocked"
    assert obs_auth.failure_class == "missing_prerequisite"

    empty_intent = TestIntentV5(
        scenario_signature="sig_empty",
        title="Empty plan",
        functionality_id="fn_3",
        functionality_name="home",
        testing_category=TestingCategory.FUNCTIONAL,
        generation_source="deterministic",
        technique="Empty",
        target_route="/",
        steps=[],
    )
    obs_empty = asyncio.run(runner.execute_intent(empty_intent))
    assert obs_empty.runner_status == "plan_invalid"
    assert obs_empty.failure_class == "plan_invalid_or_ungrounded"


_TEST_HTML = """<!doctype html>
<html>
<head><title>Phase 3 Harness</title></head>
<body>
  <div role="dialog" aria-modal="true" id="welcome-modal" style="position:fixed;inset:0;background:rgba(0,0,0,.4);z-index:99;">
    <button data-testid="close-modal" onclick="document.getElementById('welcome-modal').remove()">Close</button>
  </div>
  <main>
    <h1>Demo Shop</h1>
    <div class="product-item"><h2>Widget Alpha</h2><span>$19.99</span></div>
    <form id="demo-form" onsubmit="event.preventDefault(); document.getElementById('status').textContent='Submitted:'+document.getElementById('name-in').value;">
      <label for="name-in">Customer Name</label>
      <input id="name-in" data-testid="name-input" type="text" required />
      <label for="pwd-in">Password</label>
      <input id="pwd-in" data-testid="pwd-input" type="password" />
      <label for="sort-sel">Sort</label>
      <select id="sort-sel" data-testid="sort-select">
        <option value="asc">Low to High</option>
        <option value="desc">High to Low</option>
      </select>
      <label><input id="agree-chk" data-testid="agree-check" type="checkbox" /> Agree</label>
      <button id="sub-btn" data-testid="submit-btn" type="submit">Submit Order</button>
      <button id="dis-btn" data-testid="disabled-btn" type="button" disabled>Locked Action</button>
    </form>
    <input id="quick-in" data-testid="quick-input" placeholder="Quick task"
           onkeydown="if(event.key==='Enter'){document.getElementById('status').textContent='Entered:'+this.value;}" />
    <div id="status" role="alert"></div>
  </main>
</body>
</html>"""


class _HarnessHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(_TEST_HTML.encode("utf-8"))

    def log_message(self, format: str, *args: object) -> None:
        return


def test_runner_executes_all_11_actions_and_captures_observations() -> None:
    server = HTTPServer(("127.0.0.1", 0), _HarnessHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        model = _dummy_model(base_url)
        runner = Phase3StepRunnerV5(model, Phase3ConfigV5(headless=True, settle_ms=100))

        intent = TestIntentV5(
            scenario_signature="sig_all_11",
            title="Exercise all 11 TestStepV5 actions",
            functionality_id="fn_harness",
            functionality_name="demo_shop",
            testing_category=TestingCategory.FUNCTIONAL,
            generation_source="deterministic",
            technique="Full Action Coverage",
            target_route="/",
            steps=[
                TestStepV5(step_index=1, action="navigate", target_route="/"),
                TestStepV5(step_index=2, action="dismiss_overlay"),
                TestStepV5(
                    step_index=3,
                    action="fill",
                    control_label="Customer Name",
                    input_value="Alice",
                    locators=[LocatorSpec(strategy="testid", value="name-input")],
                ),
                TestStepV5(
                    step_index=4,
                    action="fill",
                    control_label="Password",
                    input_value="TopSecret99!",
                    locators=[LocatorSpec(strategy="testid", value="pwd-input")],
                ),
                TestStepV5(
                    step_index=5,
                    action="select",
                    control_label="Sort",
                    input_value="High to Low",
                    locators=[LocatorSpec(strategy="testid", value="sort-select")],
                ),
                TestStepV5(
                    step_index=6,
                    action="check",
                    control_label="Agree",
                    locators=[LocatorSpec(strategy="testid", value="agree-check")],
                ),
                TestStepV5(
                    step_index=7,
                    action="submit",
                    control_label="Submit Order",
                    locators=[LocatorSpec(strategy="testid", value="submit-btn")],
                ),
                TestStepV5(
                    step_index=8,
                    action="click",
                    control_label="Locked Action",
                    locators=[LocatorSpec(strategy="testid", value="disabled-btn")],
                ),
                TestStepV5(
                    step_index=9,
                    action="fill",
                    control_label="Quick task",
                    input_value="Buy milk",
                    locators=[LocatorSpec(strategy="testid", value="quick-input")],
                ),
                TestStepV5(
                    step_index=10,
                    action="press_enter",
                    control_label="Quick task",
                    locators=[LocatorSpec(strategy="testid", value="quick-input")],
                ),
                TestStepV5(step_index=11, action="set_viewport", input_value="375x812"),
                TestStepV5(
                    step_index=12,
                    action="assert",
                    control_label="Submit Order",
                    locators=[LocatorSpec(strategy="testid", value="submit-btn")],
                ),
                TestStepV5(step_index=13, action="reload"),
            ],
            oracles=[
                OracleSpecV5(
                    oracle_level=OracleLevel.STATE_TRANSITION,
                    description="Form and quick task update status cleanly",
                    check_kind="valid_form_acceptance",
                    expected_signal="Status alert rendered",
                )
            ],
        )

        obs = asyncio.run(runner.execute_intent(intent))
        assert obs.runner_status == "completed"
        assert obs.failure_class == "none"
        assert obs.credential_redacted is True
        assert obs.disabled_submit_observed is True
        assert len(obs.step_results) == 13
        # Password step was redacted
        pwd_step = next(s for s in obs.step_results if s.step_index == 4)
        assert pwd_step.input_value_sanitized == "***REDACTED***"
        # Disabled button was captured cleanly rather than timing out
        dis_step = next(s for s in obs.step_results if s.step_index == 8)
        assert dis_step.status == "disabled_control"
        # Budget accounting recorded actions and navigations
        assert obs.budget.navigations_executed >= 2
        assert obs.budget.browser_actions_executed >= 8
        assert obs.budget.total_ms > 0
        # DOM snapshot captured product item + price and viewport
        assert obs.after_snapshot is not None
        assert obs.after_snapshot.viewport_width == 375
        assert any("$19.99" in it.get("price", "") for it in obs.after_snapshot.item_entries)
    finally:
        server.shutdown()
