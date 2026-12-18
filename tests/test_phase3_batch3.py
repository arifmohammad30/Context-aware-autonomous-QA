"""Phase 3 Batch 3 tests: Closed-loop adaptation, ranking deltas, duplicate confirmation suppression,
runtime discovery follow-ups, budget enforcement, and visualization graph generation."""

from __future__ import annotations

import asyncio
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

from qa_engine_v5.models import (
    ActionType,
    ApplicationModelV5,
    BehavioralSubState,
    ControlNode,
    Functionality,
    LocatorSpec,
    PageTemplate,
)
from qa_engine_v5.neo4j_store import build_visualization_graph
from qa_engine_v5.phase2.models import OracleLevel, OracleSpecV5, TestingCategory, TestIntentV5, TestStepV5
from qa_engine_v5.phase2.planner import AdaptivePhase2PlannerV5
from qa_engine_v5.phase3 import AutonomousClosedLoopV5, LoopBudgetsV5, Phase3ConfigV5

_FLAKY_STATE = {"hits": 0}


class _ClosedLoopAppHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/api/checkout-500":
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"error":"Checkout crash"}')
            return
        if self.path == "/api/flaky":
            _FLAKY_STATE["hits"] += 1
            code = 500 if _FLAKY_STATE["hits"] == 1 else 200
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"status":"transient"}' if code == 500 else b'{"ok":true}')
            return
        if self.path == "/api/hidden-inventory":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"stock":5}')
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        html = (
            "<!doctype html><html><body><main><h1>Shop</h1>"
            "<button data-testid='btn-bug' onclick=\"fetch('/api/checkout-500')\">Pay Now</button>"
            "<button data-testid='btn-flaky' onclick=\"fetch('/api/flaky')\">Check Promo</button>"
            "<button data-testid='btn-disc' onclick=\"fetch('/api/hidden-inventory').then(()=>{document.getElementById('msg').textContent='Stock:5';})\">Check Stock</button>"
            "<div id='msg' role='alert'></div>"
            "</main></body></html>"
        )
        self.wfile.write(html.encode("utf-8"))

    def log_message(self, format: str, *args: object) -> None:
        return


def test_closed_loop_ranking_deltas_suppression_runtime_discovery_and_graph() -> None:
    _FLAKY_STATE["hits"] = 0
    server = HTTPServer(("127.0.0.1", 0), _ClosedLoopAppHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"

    try:
        model = ApplicationModelV5(
            target_url=base_url,
            mode="deterministic",
            templates=[
                PageTemplate(template_id="tpl_1", route_pattern="/", representative_url=f"{base_url}/", landmark_signature="main")
            ],
            substates=[
                BehavioralSubState(substate_id="sub_1", template_id="tpl_1", route_pattern="/", representative_url=f"{base_url}/")
            ],
            controls=[
                ControlNode(control_id="c1", canonical_key="k1", label="Pay Now", role="button", tag="button", action_type=ActionType.CLICK, locators=[LocatorSpec(strategy="testid", value="btn-bug")]),
                ControlNode(control_id="c2", canonical_key="k2", label="Check Promo", role="button", tag="button", action_type=ActionType.CLICK, locators=[LocatorSpec(strategy="testid", value="btn-flaky")]),
                ControlNode(control_id="c3", canonical_key="k3", label="Check Stock", role="button", tag="button", action_type=ActionType.CLICK, locators=[LocatorSpec(strategy="testid", value="btn-disc")]),
            ],
            functionalities=[
                Functionality(functionality_id="fn_checkout", name="checkout", category="checkout", description="Checkout flow", route_patterns=["/"], substate_ids=["sub_1"], control_ids=["c1", "c3"]),
                Functionality(functionality_id="fn_promo", name="promo", category="catalog", description="Promo check", route_patterns=["/"], substate_ids=["sub_1"], control_ids=["c2"]),
            ],
        )

        planner = AdaptivePhase2PlannerV5(model=model, mode="deterministic", strategy="adaptive")
        # Build contexts once, then inject 3 controlled intents into planner so test is 100% deterministic
        asyncio.run(planner.build_initial_plan())
        planner.intents = [
            TestIntentV5(
                intent_id="ti_bug",
                scenario_signature="sig_bug",
                title="Checkout payment 500 check",
                functionality_id="fn_checkout",
                functionality_name="checkout",
                testing_category=TestingCategory.ERROR_HANDLING,
                generation_source="deterministic",
                technique="500 check",
                target_route="/",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/"),
                    TestStepV5(step_index=2, action="click", control_id="c1", control_label="Pay Now", locators=[LocatorSpec(strategy="testid", value="btn-bug")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.TECHNICAL_HEALTH, description="No 5xx", check_kind="no_5xx_network_errors", expected_signal="0 5xx")],
                verification_mode="exploratory_only",
            ),
            TestIntentV5(
                intent_id="ti_sibling_disc",
                scenario_signature="sig_sibling_disc",
                title="Checkout stock API discovery check",
                functionality_id="fn_checkout",
                functionality_name="checkout",
                testing_category=TestingCategory.ASYNCHRONOUS,
                generation_source="deterministic",
                technique="Async stock check",
                target_route="/",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/"),
                    TestStepV5(step_index=2, action="click", control_id="c3", control_label="Check Stock", locators=[LocatorSpec(strategy="testid", value="btn-disc")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.API_UI_CONSISTENCY, description="Stock API syncs UI", check_kind="api_ui_sync_after_async", expected_signal="DOM updated")],
            ),
            TestIntentV5(
                intent_id="ti_flaky",
                scenario_signature="sig_flaky",
                title="Promo flaky 500 check",
                functionality_id="fn_promo",
                functionality_name="promo",
                testing_category=TestingCategory.ERROR_HANDLING,
                generation_source="deterministic",
                technique="Flaky check",
                target_route="/",
                steps=[
                    TestStepV5(step_index=1, action="navigate", target_route="/"),
                    TestStepV5(step_index=2, action="click", control_id="c2", control_label="Check Promo", locators=[LocatorSpec(strategy="testid", value="btn-flaky")]),
                ],
                oracles=[OracleSpecV5(oracle_level=OracleLevel.TECHNICAL_HEALTH, description="No 5xx", check_kind="no_5xx_network_errors", expected_signal="0 5xx")],
                verification_mode="exploratory_only",
            ),
        ]
        planner.rerank()

        cfg = Phase3ConfigV5(headless=True, mode="deterministic", settle_ms=150)
        budgets = LoopBudgetsV5(max_iterations=6, max_confirmation_replays=3, persist_neo4j=False)
        loop = AutonomousClosedLoopV5(model=model, phase3_config=cfg, budgets=budgets, strategy="adaptive", planner=planner)
        report = asyncio.run(loop.run())

        assert report.iterations_completed >= 3
        assert report.verdict_counts.get("validated_defect", 0) >= 1
        assert report.verdict_counts.get("potential_defect", 0) >= 1
        assert report.verdict_counts.get("passed", 0) >= 1

        # Verify duplicate confirmation suppression fired on flaky potential_defect
        flaky_trace = next(t for t in report.iteration_traces if t.selected_intent_id == "ti_flaky")
        assert flaky_trace.suppressed_duplicate_confirmation_id is not None

        # Verify genuine before/after ranking delta was recorded after validated_defect
        bug_trace = next(t for t in report.iteration_traces if t.selected_intent_id == "ti_bug")
        assert len(bug_trace.ranking_changes) >= 1

        # Verify runtime API discovery (/api/hidden-inventory) was ingested without mutating frozen Phase 1
        assert len(model.api_endpoints) == 0  # frozen Phase 1 untouched!
        assert any("/api/hidden-inventory" in d.get("note", "") for d in report.runtime_discoveries)

        # Verify visualization graph builder works cleanly from JSON
        viz = build_visualization_graph(model, plan=planner.export_plan(), loop_report=report)
        assert viz["summary"]["nodes"] >= 5
        assert viz["summary"]["edges"] >= 4
    finally:
        server.shutdown()
