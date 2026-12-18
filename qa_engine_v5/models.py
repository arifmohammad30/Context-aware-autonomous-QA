from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal
import uuid

from pydantic import BaseModel, Field


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class ActionType(str, Enum):
    CLICK = "click"
    FILL = "fill"
    SELECT = "select"
    CHECK = "check"
    UPLOAD = "upload"
    SUBMIT = "submit"


class MutationRisk(str, Enum):
    READ_ONLY = "read_only"
    STATE_MUTATING = "state_mutating"
    DESTRUCTIVE = "destructive"


class EvidenceSource(str, Enum):
    API_SCHEMA = "api_schema"
    API_ERROR = "api_error"
    DOM_CONSTRAINT = "dom_constraint"
    DOM_STRUCTURE = "dom_structure"
    UI_INTERACTION = "ui_interaction"
    LLM_SYNTHESIS = "llm_synthesis"


KnowledgeStatus = Literal["observed", "inferred", "unknown", "blocked"]


class LocatorSpec(BaseModel):
    strategy: Literal["aria", "testid", "id", "href", "css"]
    value: str
    role: str | None = None
    name: str | None = None
    frame_url: str | None = None
    in_shadow_dom: bool = False


class ControlNode(BaseModel):
    control_id: str = Field(default_factory=lambda: new_id("ctl"))
    canonical_key: str
    label: str
    role: str
    tag: str
    action_type: ActionType
    region: str = "main"  # header, nav, sidebar, main, dialog, drawer, menu, form, footer
    form_id: str | None = None
    container_signature: str | None = None
    repeat_group_key: str | None = None
    repeat_index: int = 0
    input_type: str | None = None
    required: bool = False
    constraints: dict[str, Any] = Field(default_factory=dict)
    href: str | None = None
    mutation_risk: MutationRisk = MutationRisk.READ_ONLY
    obstructed_by_modal: bool = False
    readiness_status: Literal[
        "actionable",
        "obstructed",
        "intercepted",
        "disabled",
        "offscreen",
        "hidden",
        "loading_blocked",
        "blocked_policy",
    ] = "actionable"
    overlay_kind: str | None = None
    interception_detail: str | None = None
    phase2_opportunity: bool = False
    authorized: bool = True
    block_reason: str | None = None
    locators: list[LocatorSpec] = Field(default_factory=list)
    attempts: int = 0
    executed: bool = False
    last_outcome: str | None = None
    last_duration_ms: float = 0.0


class FormContainer(BaseModel):
    form_id: str
    route_pattern: str
    title: str
    region: str = "main"
    in_modal: bool = False
    component_signature: str = ""
    input_control_ids: list[str] = Field(default_factory=list)
    submit_control_ids: list[str] = Field(default_factory=list)
    completed: bool = False
    submitted_attempts: int = 0


class ApiExchange(BaseModel):
    exchange_id: str = Field(default_factory=lambda: new_id("api"))
    method: str
    raw_url: str
    endpoint_pattern: str
    status_code: int
    is_mutating: bool = False
    request_schema: dict[str, str] = Field(default_factory=dict)
    response_schema: dict[str, str] = Field(default_factory=dict)
    response_root_kind: Literal["object", "array", "primitive", "empty"] = "empty"
    error_message: str | None = None
    validation_errors: list[str] = Field(default_factory=list)
    triggered_by_action_id: str | None = None
    duration_ms: float = 0.0


class PageTemplate(BaseModel):
    """Macro-State: structural page template invariant to dynamic items and temporary overlays."""
    template_id: str
    route_pattern: str
    representative_url: str
    title: str = ""
    primary_heading: str = ""
    landmark_signature: str
    auth_state: Literal["unknown", "anonymous", "authenticated"] = "unknown"
    headings: list[str] = Field(default_factory=list)
    heading_regions: list[dict[str, str]] = Field(default_factory=list)
    repeat_groups_capped: dict[str, int] = Field(default_factory=dict)
    card_schemas: list[dict[str, Any]] = Field(default_factory=list)
    table_schemas: list[dict[str, Any]] = Field(default_factory=list)
    visit_count: int = 1


class BehavioralSubState(BaseModel):
    """Micro-State: interactive condition inside a PageTemplate (modal, drawer, menu, tab, inline error, API state)."""
    substate_id: str
    template_id: str
    route_pattern: str
    representative_url: str
    auth_state: Literal["unknown", "anonymous", "authenticated"] = "unknown"
    active_modal_title: str | None = None
    active_overlay_kind: str | None = None  # modal, drawer, menu, cookie_banner, loading
    has_blocking_modal: bool = False
    selected_tabs: list[str] = Field(default_factory=list)
    alert_messages: list[str] = Field(default_factory=list)
    api_status_bucket: str = "none"
    control_ids: list[str] = Field(default_factory=list)
    form_ids: list[str] = Field(default_factory=list)
    snapshot_storage: dict[str, Any] | None = None
    is_mutated_branch: bool = False
    depth: int = 0
    structural_depth: int = 0
    workflow_depth: int = 0


class CausalTransition(BaseModel):
    """Causal chain: (SubState) --[Control Action]--> (API Exchanges + DOM/Dialog Delta) --> (NextSubState)."""
    transition_id: str = Field(default_factory=lambda: new_id("trn"))
    from_substate_id: str
    to_substate_id: str
    control_id: str
    control_label: str
    action_type: ActionType
    input_payload: dict[str, Any] = Field(default_factory=dict)
    api_exchanges: list[ApiExchange] = Field(default_factory=list)
    dialogs_observed: list[str] = Field(default_factory=list)
    console_errors: list[str] = Field(default_factory=list)
    dom_alerts_after: list[str] = Field(default_factory=list)
    outcome: Literal[
        "template_changed",
        "substate_changed",
        "same_state_effect",
        "no_effect",
        "blocked",
        "failed",
    ] = "same_state_effect"
    failure_reason: str | None = None
    is_mutating: bool = False
    workflow_step: bool = False
    duration_ms: float = 0.0


class DomainEntity(BaseModel):
    entity_id: str = Field(default_factory=lambda: new_id("ent"))
    name: str
    attributes: dict[str, str] = Field(default_factory=dict)
    source_endpoints: list[str] = Field(default_factory=list)
    source_routes: list[str] = Field(default_factory=list)
    operations: list[str] = Field(default_factory=list)
    related_functionalities: list[str] = Field(default_factory=list)
    evidence_source: EvidenceSource = EvidenceSource.API_SCHEMA
    evidence_refs: list[str] = Field(default_factory=list)
    knowledge_status: KnowledgeStatus = "observed"
    confidence: float = 0.85


class EntityRelationship(BaseModel):
    relationship_id: str = Field(default_factory=lambda: new_id("rel"))
    source_entity: str
    target_entity: str
    relation_type: str  # belongs_to, contains, references, creates, updates, authenticates
    evidence_refs: list[str] = Field(default_factory=list)
    knowledge_status: KnowledgeStatus = "observed"


class BusinessRule(BaseModel):
    rule_id: str = Field(default_factory=lambda: new_id("rul"))
    description: str
    route_pattern: str
    scope: Literal[
        "app_wide",
        "shared_component",
        "functionality",
        "field",
        "state_dependent",
        "cross_field",
    ] = "field"
    rule_kind: Literal[
        "declared_html_constraint",
        "observed_behavior",
        "inferred_business_rule",
        "unknown_requirement",
    ] = "declared_html_constraint"
    component_signature: str | None = None
    functionality_name: str | None = None
    entity_name: str | None = None
    field_name: str | None = None
    evidence_source: EvidenceSource
    evidence_refs: list[str] = Field(default_factory=list)
    verified_message: str | None = None
    knowledge_status: KnowledgeStatus = "observed"
    confidence: float = 0.85


class Functionality(BaseModel):
    functionality_id: str = Field(default_factory=lambda: new_id("fn"))
    name: str
    category: str  # authentication, catalog, search_filter, sorting, pagination, cart_checkout, form, dialog, navigation, interactive
    description: str
    route_patterns: list[str] = Field(default_factory=list)
    substate_ids: list[str] = Field(default_factory=list)
    control_ids: list[str] = Field(default_factory=list)
    operations: list[str] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    observable_outcomes: list[str] = Field(default_factory=list)
    api_endpoints: list[str] = Field(default_factory=list)
    entity_names: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    status: Literal["observed", "demonstrated", "blocked"] = "observed"
    knowledge_status: KnowledgeStatus = "observed"
    confidence: float = 0.85


class Workflow(BaseModel):
    workflow_id: str = Field(default_factory=lambda: new_id("wf"))
    name: str
    goal: str = ""
    description: str
    status: Literal["completed", "partial", "blocked", "inferred"] = "partial"
    preconditions: list[str] = Field(default_factory=list)
    completion_condition: str = ""
    entities_involved: list[str] = Field(default_factory=list)
    step_transition_ids: list[str] = Field(default_factory=list)
    step_summaries: list[str] = Field(default_factory=list)
    route_sequence: list[str] = Field(default_factory=list)
    apis_invoked: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    contains_mutation: bool = False
    completed: bool = False


class RiskIndicator(BaseModel):
    risk_id: str = Field(default_factory=lambda: new_id("rsk"))
    kind: str  # console_error, api_4xx, api_5xx, obstructed_control, destructive_action, auth_boundary, slow_response, unverified_behavior
    severity: Literal["low", "medium", "high"] = "medium"
    route_pattern: str
    description: str
    evidence_refs: list[str] = Field(default_factory=list)
    knowledge_status: KnowledgeStatus = "observed"


class NonFunctionalObservation(BaseModel):
    obs_id: str = Field(default_factory=lambda: new_id("nfr"))
    category: Literal["performance", "accessibility", "responsiveness", "security", "reliability", "observability"]
    metric_name: str
    value: str
    route_pattern: str = "*"
    detail: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


class CoverageBoundary(BaseModel):
    boundary_id: str = Field(default_factory=lambda: new_id("bnd"))
    kind: Literal[
        "auth_wall",
        "cross_origin_iframe",
        "external_link",
        "destructive_guard",
        "mutating_replay_skip",
        "repeat_list_cap",
        "budget_cap",
        "closed_shadow_dom",
        "overlay_interception",
        "unactionable_control",
    ]
    route_pattern: str
    detail: str


class LLMInvocationRecord(BaseModel):
    invocation_id: str = Field(default_factory=lambda: new_id("llm"))
    purpose: str
    provider: str
    model: str
    key_slot: int = 0
    duration_ms: float = 0.0
    status: Literal["succeeded", "rate_limited", "timeout", "http_error", "parse_error", "schema_rejected", "error"] = "succeeded"
    accepted: bool = False
    changes_applied: list[str] = Field(default_factory=list)
    rejected_reason: str | None = None
    error_message: str | None = None


class TimingBreakdown(BaseModel):
    perception_seconds: float = 0.0
    navigation_seconds: float = 0.0
    interaction_seconds: float = 0.0
    restoration_seconds: float = 0.0
    llm_seconds: float = 0.0
    synthesis_seconds: float = 0.0
    total_seconds: float = 0.0


class FunctionalityReadiness(BaseModel):
    functionality_id: str
    functionality_name: str
    category: str
    overall_readiness: Literal["ready", "partial", "limited", "blocked"]
    operations_status: Literal["available", "partial", "missing", "blocked"]
    controls_status: Literal["available", "partial", "missing", "blocked"]
    inputs_and_constraints_status: Literal["available", "partial", "missing", "blocked"]
    preconditions_status: Literal["available", "partial", "missing", "blocked"]
    entities_status: Literal["available", "partial", "missing", "blocked"]
    workflow_paths_status: Literal["available", "partial", "missing", "blocked"]
    outcomes_status: Literal["available", "partial", "missing", "blocked"]
    verification_evidence_status: Literal["available", "partial", "missing", "blocked"]
    risk_indicators_status: Literal["available", "partial", "missing", "blocked"]
    limitations: list[str] = Field(default_factory=list)


class Phase2ReadinessReport(BaseModel):
    ready_count: int = 0
    partial_count: int = 0
    limited_count: int = 0
    blocked_count: int = 0
    phase2_testing_opportunities: list[str] = Field(default_factory=list)
    unexplored_explanations: list[str] = Field(default_factory=list)
    functionality_assessments: list[FunctionalityReadiness] = Field(default_factory=list)


class KnowledgeCategoryAudit(BaseModel):
    category_number: int
    category_name: str
    status: KnowledgeStatus
    item_count: int
    evidence_grounded_count: int
    notes: str = ""


class CoverageMetrics(BaseModel):
    routes_discovered: int = 0
    routes_visited: int = 0
    route_coverage: float = 0.0
    templates_discovered: int = 0
    substates_discovered: int = 0
    controls_discovered_total: int = 0
    state_actions_authorized: int = 0
    state_actions_executed: int = 0
    state_action_coverage: float = 0.0
    unique_controls_authorized: int = 0
    unique_controls_executed: int = 0
    unique_control_coverage: float = 0.0
    forms_discovered: int = 0
    forms_completed: int = 0
    api_endpoints_discovered: int = 0
    actions_attempted: int = 0
    actions_succeeded: int = 0
    actions_failed: int = 0
    actions_blocked: int = 0
    workflows_completed: int = 0
    workflows_partial: int = 0
    workflows_blocked: int = 0


class ExplorationBudgets(BaseModel):
    max_duration_seconds: float = 90.0
    max_actions: int = 60
    max_templates: int = 30
    max_substates: int = 60
    max_depth: int = 8
    max_structural_depth: int = 4
    max_workflow_depth: int = 8
    max_repeat_samples: int = 2
    max_llm_requests: int = 6
    llm_timeout_seconds: float = 20.0


class ExplorationConfig(BaseModel):
    target_url: str
    mode: Literal["deterministic", "hybrid"] = "hybrid"
    headless: bool = True
    budgets: ExplorationBudgets = Field(default_factory=ExplorationBudgets)
    auth_credentials: dict[str, str] | None = None
    llm_model: str | None = None


class ApplicationModelV5(BaseModel):
    schema_version: str = "5.1.0"
    run_id: str = Field(default_factory=lambda: new_id("runv5"))
    target_url: str
    mode: Literal["deterministic", "hybrid"]
    auth_scope: Literal["anonymous", "authenticated_attempted", "authenticated_verified"] = "anonymous"
    started_at: str = Field(default_factory=utc_now)
    finished_at: str | None = None
    duration_seconds: float = 0.0
    llm_requests: int = 0
    llm_invocations: list[LLMInvocationRecord] = Field(default_factory=list)
    termination_reason: str = "completed"
    architecture: str = "unknown"
    domain: str = "general_web"
    summary: str = ""
    templates: list[PageTemplate] = Field(default_factory=list)
    substates: list[BehavioralSubState] = Field(default_factory=list)
    controls: list[ControlNode] = Field(default_factory=list)
    forms: list[FormContainer] = Field(default_factory=list)
    transitions: list[CausalTransition] = Field(default_factory=list)
    api_endpoints: list[ApiExchange] = Field(default_factory=list)
    entities: list[DomainEntity] = Field(default_factory=list)
    entity_relationships: list[EntityRelationship] = Field(default_factory=list)
    business_rules: list[BusinessRule] = Field(default_factory=list)
    functionalities: list[Functionality] = Field(default_factory=list)
    workflows: list[Workflow] = Field(default_factory=list)
    risk_indicators: list[RiskIndicator] = Field(default_factory=list)
    non_functional_observations: list[NonFunctionalObservation] = Field(default_factory=list)
    coverage_boundaries: list[CoverageBoundary] = Field(default_factory=list)
    unvisited_routes: list[str] = Field(default_factory=list)
    coverage: CoverageMetrics = Field(default_factory=CoverageMetrics)
    timing: TimingBreakdown = Field(default_factory=TimingBreakdown)
    knowledge_audit_16: list[KnowledgeCategoryAudit] = Field(default_factory=list)
    phase2_readiness: Phase2ReadinessReport = Field(default_factory=Phase2ReadinessReport)
