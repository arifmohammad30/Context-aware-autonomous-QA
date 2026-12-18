"""Phase 3 V5 Data Models: Execution Traces, Runtime Observations, Oracles, Confirmation & Budgets."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from ..models import ApiExchange, new_id, utc_now

ExecutionFailureClass = Literal[
    "none",
    "plan_invalid_or_ungrounded",
    "missing_prerequisite",
    "policy_blocked",
    "locator_not_found",
    "action_timeout_or_intercepted",
    "navigation_failed",
    "browser_exception",
    "environmental_failure",
]

ActionOutcomeStatus = Literal[
    "succeeded",
    "failed",
    "blocked",
    "skipped",
    "disabled_control",
]

RunnerStatus = Literal[
    "completed",
    "setup_failed",
    "step_failed",
    "blocked",
    "plan_invalid",
]

VerdictV5 = Literal[
    "passed",
    "validated_defect",
    "potential_defect",
    "inconclusive",
    "execution_failed",
    "blocked",
]


class Phase3ConfigV5(BaseModel):
    """Runtime execution configuration for Phase 3 V5."""

    headless: bool = True
    mode: Literal["deterministic", "hybrid"] = "deterministic"
    auth_credentials: dict[str, str] | None = None
    allow_active_security: bool = False
    step_timeout_ms: int = 6000
    navigation_timeout_ms: int = 12000
    settle_ms: int = 350
    async_settle_ms: int = 2500
    max_confirmation_replays: int = 1
    llm_model: str | None = None


class BudgetAccountingV5(BaseModel):
    """Strict resource & budget accounting for fair baseline comparisons."""

    browser_actions_executed: int = 0
    navigations_executed: int = 0
    execution_attempts: int = 0
    confirmation_replays: int = 0
    llm_calls: int = 0
    setup_ms: float = 0.0
    steps_ms: float = 0.0
    observation_ms: float = 0.0
    total_ms: float = 0.0


class RuntimeDOMSnapshot(BaseModel):
    """Structured browser DOM, layout, accessibility, and domain-item snapshot."""

    url: str = ""
    normalized_route: str = "/"
    template_id: str = ""
    substate_id: str = ""
    title: str = ""
    primary_heading: str = ""
    headings: list[str] = Field(default_factory=list)
    visible_text_excerpt: str = ""
    visible_text_length: int = 0
    alert_messages: list[str] = Field(default_factory=list)
    validation_messages: list[str] = Field(default_factory=list)
    invalid_form_fields: list[str] = Field(default_factory=list)
    disabled_submit_labels: list[str] = Field(default_factory=list)
    has_login_form: bool = False
    has_logout_control: bool = False
    active_overlay_kind: str | None = None
    has_blocking_modal: bool = False
    interactive_control_count: int = 0
    input_values: dict[str, str] = Field(default_factory=dict)
    item_entries: list[dict[str, str]] = Field(default_factory=list)  # [{title, price, text}] for sort/cart/detail checks
    viewport_width: int = 1366
    viewport_height: int = 840
    scroll_width: int = 1366
    has_horizontal_overflow: bool = False
    focused_tag: str = ""
    focused_accessible_name: str = ""
    focus_visible_ring: bool = False
    unlabeled_interactive_count: int = 0
    injected_xss_node_count: int = 0
    captured_at: str = Field(default_factory=utc_now)


class StepExecutionResult(BaseModel):
    """Exact execution trace of a single TestStepV5."""

    step_index: int
    action: str
    target_route: str | None = None
    control_id: str | None = None
    control_label: str | None = None
    status: ActionOutcomeStatus
    failure_class: ExecutionFailureClass = "none"
    resolved_url: str | None = None
    resolved_locator_strategy: str | None = None
    resolved_locator_value: str | None = None
    input_value_sanitized: str | None = None
    disabled_control_observed: bool = False
    error_message: str = ""
    timing_ms: float = 0.0
    route_before: str = ""
    route_after: str = ""
    api_exchanges_count: int = 0
    new_console_errors_count: int = 0
    dialogs_observed: list[str] = Field(default_factory=list)
    note: str = ""


class RuntimeObservationBundle(BaseModel):
    """Complete multi-channel runtime evidence collected by Phase3StepRunnerV5 for one TestIntentV5."""

    bundle_id: str = Field(default_factory=lambda: new_id("obs"))
    intent_id: str
    intent_title: str
    testing_category: str
    target_route: str
    runner_status: RunnerStatus
    failure_class: ExecutionFailureClass = "none"
    failure_reason: str = ""
    prerequisite_logs: list[str] = Field(default_factory=list)
    auth_context_used: Literal["anonymous", "authenticated_session", "none"] = "none"
    credential_redacted: bool = False
    before_snapshot: RuntimeDOMSnapshot | None = None
    after_snapshot: RuntimeDOMSnapshot | None = None
    intermediate_snapshots: list[RuntimeDOMSnapshot] = Field(default_factory=list)
    step_results: list[StepExecutionResult] = Field(default_factory=list)
    api_exchanges: list[ApiExchange] = Field(default_factory=list)
    http_5xx: list[str] = Field(default_factory=list)
    http_4xx: list[str] = Field(default_factory=list)
    console_errors: list[str] = Field(default_factory=list)
    page_errors: list[str] = Field(default_factory=list)
    recovery_probe_console_errors: list[str] = Field(default_factory=list)
    dialogs: list[str] = Field(default_factory=list)
    blocked_external_requests: list[str] = Field(default_factory=list)
    disabled_submit_observed: bool = False
    server_state_mutated: bool = False
    mutation_scope: Literal["none", "client_only", "server_mutating_suspected"] = "none"
    newly_observed_routes: list[str] = Field(default_factory=list)
    newly_observed_apis: list[str] = Field(default_factory=list)
    budget: BudgetAccountingV5 = Field(default_factory=BudgetAccountingV5)
    created_at: str = Field(default_factory=utc_now)


# --- Forward-compatible contracts for Batch 2 (Oracle/Confirmation) & Batch 3 (Closed Loop) ---


class OracleEvaluationResult(BaseModel):
    oracle_level: str
    check_kind: str
    description: str
    status: Literal["passed", "failed", "inconclusive", "not_applicable"]
    detail: str = ""
    evidence_channels_used: list[str] = Field(default_factory=list)
    llm_assisted: bool = False


class ConfirmationResult(BaseModel):
    attempted: bool = False
    reproduced: bool | None = None
    fault_signature: str = ""
    confirmation_source: Literal["none", "inline_phase3", "phase2_queued"] = "none"
    server_state_caveat: str = ""
    attribution_summary: str = ""
    replay_timing_ms: float = 0.0


class ExecutionRecordV5(BaseModel):
    __test__ = False
    record_id: str = Field(default_factory=lambda: new_id("exec5"))
    baseline_run_id: str
    plan_id: str
    intent_id: str
    scenario_signature: str
    title: str
    functionality_id: str
    functionality_name: str
    testing_category: str
    verification_mode: str
    verdict: VerdictV5
    failure_class: ExecutionFailureClass = "none"
    oracle_reason: str = ""
    oracle_results: list[OracleEvaluationResult] = Field(default_factory=list)
    filtered_environmental_errors: list[str] = Field(default_factory=list)
    confirmation: ConfirmationResult = Field(default_factory=ConfirmationResult)
    observation: RuntimeObservationBundle
    created_at: str = Field(default_factory=utc_now)


class LoopBudgetsV5(BaseModel):
    """Configurable budget safeguards for fair baseline comparisons and bounded autonomous runs."""

    max_iterations: int = 8
    max_total_duration_seconds: float = 120.0
    max_browser_actions: int = 120
    max_confirmation_replays: int = 4
    max_llm_calls: int = 6
    max_runtime_discoveries_per_func: int = 2
    use_historical_memory: bool = False
    persist_neo4j: bool = False


class RankingSnapshotItem(BaseModel):
    rank: int
    intent_id: str
    title: str
    category: str
    score: float
    rationale: str = ""


class LoopIterationTraceV5(BaseModel):
    iteration: int
    selected_intent_id: str
    selected_title: str
    selected_score_before: float
    verdict: VerdictV5
    failure_class: ExecutionFailureClass = "none"
    feedback_action: str = ""
    suppressed_duplicate_confirmation_id: str | None = None
    runtime_discoveries_ingested: list[dict[str, Any]] = Field(default_factory=list)
    top_before: list[RankingSnapshotItem] = Field(default_factory=list)
    top_after: list[RankingSnapshotItem] = Field(default_factory=list)
    ranking_changes: list[str] = Field(default_factory=list)
    coverage_after: dict[str, int] = Field(default_factory=dict)


class ClosedLoopReportV5(BaseModel):
    report_id: str = Field(default_factory=lambda: new_id("loop5"))
    baseline_run_id: str
    plan_id: str
    target_url: str
    mode: Literal["deterministic", "hybrid"]
    strategy: str
    termination_reason: str = "completed"
    iterations_completed: int = 0
    verdict_counts: dict[str, int] = Field(default_factory=dict)
    failure_class_counts: dict[str, int] = Field(default_factory=dict)
    hydrated_historical_defects: list[dict[str, Any]] = Field(default_factory=list)
    iteration_traces: list[LoopIterationTraceV5] = Field(default_factory=list)
    records: list[ExecutionRecordV5] = Field(default_factory=list)
    runtime_discoveries: list[dict[str, Any]] = Field(default_factory=list)
    final_coverage_summary: dict[str, int] = Field(default_factory=dict)
    neo4j_status: dict[str, Any] = Field(default_factory=dict)
    total_budget: BudgetAccountingV5 = Field(default_factory=BudgetAccountingV5)
    created_at: str = Field(default_factory=utc_now)
