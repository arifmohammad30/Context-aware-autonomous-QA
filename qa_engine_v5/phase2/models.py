from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

from ..models import (
    ApiExchange,
    BusinessRule,
    ControlNode,
    DomainEntity,
    EntityRelationship,
    FormContainer,
    LocatorSpec,
    NonFunctionalObservation,
    RiskIndicator,
    Workflow,
    new_id,
    utc_now,
)


class TestingCategory(str, Enum):
    """Complete 22-category UI testing taxonomy."""
    UI_ELEMENT = "ui_element"
    FUNCTIONAL = "functional"
    NAVIGATION = "navigation"
    FORM = "form"
    INPUT_VALIDATION = "input_validation"
    WORKFLOW = "workflow"
    STATE = "state"
    BUSINESS_LOGIC = "business_logic"
    DATA_INTEGRITY = "data_integrity"
    ERROR_HANDLING = "error_handling"
    AUTHENTICATION = "authentication"
    AUTHORIZATION = "authorization"
    ASYNCHRONOUS = "asynchronous"
    VISUAL = "visual"
    RESPONSIVE = "responsive"
    ACCESSIBILITY = "accessibility"
    COMPATIBILITY = "compatibility"
    USABILITY = "usability"
    PERFORMANCE = "performance"
    RECOVERY = "recovery"
    SECURITY = "security"
    LOCALIZATION = "localization"


ALL_22_CATEGORIES: tuple[TestingCategory, ...] = tuple(TestingCategory)


class GlobalAppContext(BaseModel):
    """Level 1 Context: application-wide capabilities, auth scope, shared rules, and NFRs."""
    run_id: str
    target_url: str
    architecture: str
    domain: str
    auth_scope: str
    summary: str
    total_routes_discovered: int
    total_routes_visited: int
    has_backend_apis: bool = False
    has_authentication: bool = False
    has_commerce_flow: bool = False
    has_locale_controls: bool = False
    shared_component_rules: list[BusinessRule] = Field(default_factory=list)
    global_nfrs: list[NonFunctionalObservation] = Field(default_factory=list)
    unvisited_routes: list[str] = Field(default_factory=list)


class RelationalNeighbor(BaseModel):
    """Connected functionality linked via shared entities, entity relationships, or multi-route workflows."""
    functionality_id: str
    functionality_name: str
    category: str
    route_patterns: list[str] = Field(default_factory=list)
    connection_reason: str  # shared_entity:Product, entity_rel:Product-added_to->Cart, workflow:wf_...
    shared_entities: list[str] = Field(default_factory=list)


class RelationalContext(BaseModel):
    """Level 3 Context: cross-functionality dependencies, shared entities, and workflows."""
    connected_functionalities: list[RelationalNeighbor] = Field(default_factory=list)
    entity_relationships: list[EntityRelationship] = Field(default_factory=list)
    cross_route_workflows: list[Workflow] = Field(default_factory=list)
    upstream_preconditions: list[str] = Field(default_factory=list)


class FunctionalityBehaviorProfile(BaseModel):
    """Explicit functionality-level behavioral understanding derived from Phase 1 knowledge."""
    purpose: str
    primary_inputs: list[str] = Field(default_factory=list)
    primary_actions: list[str] = Field(default_factory=list)
    affected_entities: list[str] = Field(default_factory=list)
    expected_transformations: list[str] = Field(default_factory=list)
    candidate_invariants: list[str] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)
    observable_outcomes: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    unknowns: list[str] = Field(default_factory=list)


class LocalFunctionalityContext(BaseModel):
    """Level 2 Context: local controls, forms, rules, entities, APIs, states, risks, behavioral profile, and capabilities."""
    functionality_id: str
    functionality_name: str
    functionality_category: str
    description: str
    status: str
    route_patterns: list[str] = Field(default_factory=list)
    substate_ids: list[str] = Field(default_factory=list)
    controls: list[ControlNode] = Field(default_factory=list)
    forms: list[FormContainer] = Field(default_factory=list)
    business_rules: list[BusinessRule] = Field(default_factory=list)
    entities: list[DomainEntity] = Field(default_factory=list)
    apis: list[ApiExchange] = Field(default_factory=list)
    workflows: list[Workflow] = Field(default_factory=list)
    risks: list[RiskIndicator] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    observable_outcomes: list[str] = Field(default_factory=list)
    phase2_opportunities: list[str] = Field(default_factory=list)
    behavior_profile: FunctionalityBehaviorProfile | None = None
    capabilities: dict[str, bool] = Field(default_factory=dict)


class FunctionalityTestContext(BaseModel):
    """Unified 3-level context supplied to Phase 2 applicability, retrieval, and generation."""
    global_ctx: GlobalAppContext
    local: LocalFunctionalityContext
    relational: RelationalContext


class CategoryApplicability(BaseModel):
    """4-dimensional applicability evaluation for one (Functionality, TestingCategory) pair."""
    functionality_id: str
    functionality_name: str
    category: TestingCategory
    applicability: Literal["applicable", "conditional", "not_applicable", "unknown"]
    automation_support: Literal["full", "partial", "unsupported"]
    evidence_confidence: Literal["high", "medium", "low"]
    execution_readiness: Literal["ready", "blocked", "requires_exploration"]
    evidence_reason: str
    evidence_refs: list[str] = Field(default_factory=list)


class KBEntryV5(BaseModel):
    """Structured Testing KB or 3-layer Defect KB entry mapped to the 22 testing categories."""
    entry_id: str
    source: Literal["testing_kb", "historical_defect_kb", "learned_history"]
    defect_layer: Literal["methodology", "general_pattern", "historical_bug", "local_validated_memory"] = "methodology"
    source_reference: str = ""
    source_url: str = ""
    title: str
    category: str
    testing_categories: list[TestingCategory] = Field(default_factory=list)
    required_capabilities: list[str] = Field(default_factory=list)
    testing_technique: str = ""
    domain_tags: list[str] = Field(default_factory=list)
    principle_or_pattern: str
    applicable_surfaces: list[str] = Field(default_factory=list)
    test_strategy: str
    expected_behavior: str
    concrete_test_vectors: list[dict[str, str]] = Field(default_factory=list)
    oracle_checks: list[str] = Field(default_factory=list)
    anti_patterns_or_false_positives: str = ""
    empirical_prevalence: str = ""
    recommended_input_profile: Literal["normal", "boundary", "empty", "special_chars", "none"] = "normal"
    severity_weight: float = Field(default=0.6, ge=0.0, le=1.0)


class RetrievedKBHitV5(BaseModel):
    entry: KBEntryV5
    score: float
    capability_match_ratio: float = 1.0
    matched_terms: list[str] = Field(default_factory=list)


class OracleLevel(str, Enum):
    """7-level behavioral oracle hierarchy (strongest to baseline technical health)."""
    EXPLICIT_REQUIREMENT = "explicit_requirement"
    INVARIANT = "invariant"
    METAMORPHIC_RELATION = "metamorphic_relation"
    STATE_TRANSITION = "state_transition"
    CROSS_COMPONENT_CONSISTENCY = "cross_component_consistency"
    API_UI_CONSISTENCY = "api_ui_consistency"
    TECHNICAL_HEALTH = "technical_health"


class OracleSpecV5(BaseModel):
    oracle_level: OracleLevel
    description: str
    check_kind: str  # e.g. validation_rejection, numeric_monotonicity, cart_item_consistency, api_status_match, no_console_error
    expected_signal: str
    non_circular: bool = True
    confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)


class TestStepV5(BaseModel):
    step_index: int
    action: Literal["navigate", "dismiss_overlay", "fill", "select", "check", "click", "submit", "press_enter", "reload", "set_viewport", "assert"]
    target_route: str | None = None
    control_id: str | None = None
    control_label: str | None = None
    locators: list[LocatorSpec] = Field(default_factory=list)
    input_value: str | None = None
    note: str = ""


class PriorityBreakdownV5(BaseModel):
    risk: float = 0.0
    functional_importance: float = 0.0
    kb_relevance: float = 0.0
    historical_defect_relevance: float = 0.0
    coverage_gap: float = 0.0
    novelty: float = 0.0
    oracle_confidence: float = 0.0
    execution_cost_penalty: float = 0.0
    state_proximity: float = 0.0
    historical_feedback: float = 0.0
    scenario_redundancy_penalty: float = 0.0
    total_score: float = 0.0


class TestIntentV5(BaseModel):
    """Executable, evidence-grounded Phase 2 test intent ready for Phase 3 execution."""
    __test__ = False
    intent_id: str = Field(default_factory=lambda: new_id("ti5"))
    scenario_signature: str  # stable dedup key: func_id|category|technique|target_control|vector_kind
    title: str
    functionality_id: str
    functionality_name: str
    testing_category: TestingCategory
    generation_source: Literal["deterministic", "knowledge_driven", "llm_assisted"]
    technique: str
    target_route: str
    related_routes: list[str] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    steps: list[TestStepV5] = Field(default_factory=list)
    oracles: list[OracleSpecV5] = Field(default_factory=list)
    verification_mode: Literal["assertive", "exploratory_only"] = "assertive"
    feasible: bool = True
    static_feasible: bool = True
    pre_execution_readiness: Literal[
        "ready_for_execution",
        "requires_prerequisite_workflow",
        "requires_credentials",
        "blocked_by_policy",
        "unobservable",
    ] = "ready_for_execution"
    oracle_suitable: bool = True
    oracle_suitability_reason: str = "suitable"
    prerequisite_reachability: Literal["satisfied", "reachable_via_workflow", "requires_credentials", "unreachable"] = "satisfied"
    security_authorization: Literal["not_security", "benign_safe_probe", "requires_explicit_authorization"] = "not_security"
    dual_rag_fusion_detail: str = ""
    feasibility_reason: str = "grounded_and_statically_feasible"
    kb_references: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    priority: PriorityBreakdownV5 = Field(default_factory=PriorityBreakdownV5)
    ranking_rationale: str = ""
    execution_status: Literal["pending", "executed", "deferred", "blocked"] = "pending"
    last_verdict: Literal["passed", "validated_defect", "potential_defect", "inconclusive", "execution_failed", "blocked"] | None = None


class ScenarioRecord(BaseModel):
    intent_id: str
    scenario_signature: str
    title: str
    generation_source: str
    verification_mode: str
    execution_status: str = "pending"
    verdict: str | None = None


class CategoryCoverageSummary(BaseModel):
    category: TestingCategory
    applicability: str
    execution_readiness: str
    generated: int = 0
    attempts: int = 0
    executed: int = 0
    exploratory_covered: int = 0
    verified_behavioral_covered: int = 0
    passed: int = 0
    validated_defects: int = 0
    potential_defects: int = 0
    inconclusive: int = 0
    failed_or_blocked: int = 0
    remaining: int = 0
    scenarios: list[ScenarioRecord] = Field(default_factory=list)


class FunctionalityCoverageSummary(BaseModel):
    functionality_id: str
    functionality_name: str
    functionality_category: str
    categories: list[CategoryCoverageSummary] = Field(default_factory=list)


class CoverageMatrixV5(BaseModel):
    """3-level Coverage Matrix: Functionality -> Testing Category -> Test Scenario."""
    total_functionalities: int = 0
    total_applicable_cells: int = 0
    total_scenarios_generated: int = 0
    total_attempts: int = 0
    total_scenarios_executed: int = 0
    total_exploratory_covered: int = 0
    total_verified_behavioral_covered: int = 0
    total_confirmed_defects: int = 0
    functionalities: list[FunctionalityCoverageSummary] = Field(default_factory=list)


class RuntimeKnowledgeLayer(BaseModel):
    """Separate runtime learning memory so the frozen Phase 1 baseline model is never mutated."""
    baseline_run_id: str
    updated_at: str = Field(default_factory=utc_now)
    executed_scenario_signatures: list[str] = Field(default_factory=list)
    confirmed_defect_ids: list[str] = Field(default_factory=list)
    potential_defect_ids: list[str] = Field(default_factory=list)
    inconclusive_intent_ids: list[str] = Field(default_factory=list)
    deferred_intent_ids: list[str] = Field(default_factory=list)
    newly_discovered_notes: list[str] = Field(default_factory=list)
    feedback_events: list[dict[str, Any]] = Field(default_factory=list)


class Phase2PlanV5(BaseModel):
    schema_version: str = "5.2.0"
    plan_id: str = Field(default_factory=lambda: new_id("p2v5"))
    baseline_run_id: str
    target_url: str
    mode: Literal["deterministic", "hybrid"]
    strategy: Literal["adaptive", "risk_only", "coverage_only", "random"] = "adaptive"
    created_at: str = Field(default_factory=utc_now)
    global_context: GlobalAppContext
    applicability_matrix: list[CategoryApplicability] = Field(default_factory=list)
    ranked_intents: list[TestIntentV5] = Field(default_factory=list)
    rejected_intents: list[TestIntentV5] = Field(default_factory=list)
    coverage_matrix: CoverageMatrixV5 = Field(default_factory=CoverageMatrixV5)
    runtime_knowledge: RuntimeKnowledgeLayer
    llm_refinement_summary: dict[str, Any] = Field(default_factory=dict)
