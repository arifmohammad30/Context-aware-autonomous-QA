from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Literal

from ..llm import HybridLLMClient
from ..models import ApplicationModelV5, utc_now
from .context_builder import build_functionality_contexts
from .generator import generate_all_candidates
from .knowledge_base import DualRAGRetrieverV5
from .models import (
    CategoryApplicability,
    CategoryCoverageSummary,
    CoverageMatrixV5,
    FunctionalityCoverageSummary,
    FunctionalityTestContext,
    GlobalAppContext,
    OracleLevel,
    Phase2PlanV5,
    PriorityBreakdownV5,
    RetrievedKBHitV5,
    RuntimeKnowledgeLayer,
    ScenarioRecord,
    TestIntentV5,
    TestingCategory,
)

StrategyName = Literal["adaptive", "risk_only", "coverage_only", "random"]

_CRITICAL_FUNC_CATS = {"authentication": 1.0, "cart_checkout": 0.95, "form": 0.80, "catalog": 0.75, "search_filter": 0.70, "sorting": 0.70}
_CRITICAL_TEST_CATS = {
    TestingCategory.AUTHENTICATION: 0.92,
    TestingCategory.DATA_INTEGRITY: 0.90,
    TestingCategory.BUSINESS_LOGIC: 0.88,
    TestingCategory.WORKFLOW: 0.86,
    TestingCategory.INPUT_VALIDATION: 0.86,
    TestingCategory.FUNCTIONAL: 0.84,
    TestingCategory.STATE: 0.84,
    TestingCategory.FORM: 0.82,
    TestingCategory.ASYNCHRONOUS: 0.80,
    TestingCategory.ERROR_HANDLING: 0.78,
    TestingCategory.SECURITY: 0.76,
    TestingCategory.RECOVERY: 0.70,
    TestingCategory.ACCESSIBILITY: 0.62,
    TestingCategory.RESPONSIVE: 0.58,
}
_ORACLE_STRENGTH = {
    OracleLevel.EXPLICIT_REQUIREMENT: 1.0,
    OracleLevel.CROSS_COMPONENT_CONSISTENCY: 0.95,
    OracleLevel.API_UI_CONSISTENCY: 0.92,
    OracleLevel.INVARIANT: 0.90,
    OracleLevel.METAMORPHIC_RELATION: 0.88,
    OracleLevel.STATE_TRANSITION: 0.75,
    OracleLevel.TECHNICAL_HEALTH: 0.35,
}


@dataclass(frozen=True)
class AdaptiveWeightsV5:
    risk: float = 0.18
    functional_importance: float = 0.14
    kb_relevance: float = 0.12
    historical_defect_relevance: float = 0.14
    coverage_gap: float = 0.14
    novelty: float = 0.10
    oracle_confidence: float = 0.12
    state_proximity: float = 0.06
    execution_cost_penalty: float = 0.05
    historical_feedback: float = 0.15


class AdaptivePhase2PlannerV5:
    """Knowledge-Driven Adaptive Test Planner with 3-Level Coverage Matrix, Scenario-Level
    Redundancy Management, and Separate Runtime Knowledge Layer (never mutates frozen Phase 1).
    """

    def __init__(
        self,
        model: ApplicationModelV5,
        mode: Literal["deterministic", "hybrid"] = "deterministic",
        strategy: StrategyName = "adaptive",
        weights: AdaptiveWeightsV5 | None = None,
        rag: DualRAGRetrieverV5 | None = None,
        llm: HybridLLMClient | None = None,
        random_seed: int = 42,
    ) -> None:
        self.model = model
        self.mode = mode
        self.strategy = strategy
        self.weights = weights or AdaptiveWeightsV5()
        self.rag = rag or DualRAGRetrieverV5()
        self.llm = llm or (HybridLLMClient(max_requests=2) if mode == "hybrid" else None)
        self._rng = random.Random(random_seed)

        self.global_ctx: GlobalAppContext
        self.contexts: list[FunctionalityTestContext]
        self.global_ctx, self.contexts = build_functionality_contexts(model)
        self._ctx_by_fid = {c.local.functionality_id: c for c in self.contexts}

        self.applicability_matrix: list[CategoryApplicability] = []
        self.intents: list[TestIntentV5] = []
        self.rejected_intents: list[TestIntentV5] = []
        self._kb_hits: dict[str, list[RetrievedKBHitV5]] = {}
        self.llm_summary: dict[str, Any] = {}
        self.runtime_knowledge = RuntimeKnowledgeLayer(baseline_run_id=model.run_id)
        self._current_route: str = model.templates[0].route_pattern if model.templates else "/"

        # Runtime tracking separating attempts, exploratory coverage, verified behavioral coverage, and defect clustering
        self._executed_sigs: set[str] = set()
        self._verified_behavioral_sigs: set[str] = set()
        self._passed_technique_keys: set[tuple[str, str, str]] = set()
        self._executed_per_cell: dict[tuple[str, str], int] = defaultdict(int)
        self._defect_boost_funcs: dict[str, float] = defaultdict(float)
        self._confirmation_boost_ids: dict[str, float] = defaultdict(float)
        self._inconclusive_penalties: dict[str, float] = defaultdict(float)

    async def build_initial_plan(self) -> Phase2PlanV5:
        (
            self.applicability_matrix,
            self.intents,
            self.rejected_intents,
            self._kb_hits,
            self.llm_summary,
        ) = await generate_all_candidates(
            model=self.model,
            contexts=self.contexts,
            rag=self.rag,
            mode=self.mode,
            llm=self.llm,
        )
        self.rerank()
        return self.export_plan()

    def _score_intent(self, intent: TestIntentV5) -> PriorityBreakdownV5:
        ctx = self._ctx_by_fid.get(intent.functionality_id)
        loc = ctx.local if ctx else None
        rel = ctx.relational if ctx else None

        # 1. Risk (domain + observed Phase 1 risks + Phase 2 opportunities; benign probes capped below critical business faults)
        cat_risk = _CRITICAL_TEST_CATS.get(intent.testing_category, 0.55)
        if intent.security_authorization == "benign_safe_probe":
            cat_risk = min(cat_risk, 0.70)
        obs_risk = min(1.0, (len(loc.risks) * 0.25 + len(loc.phase2_opportunities) * 0.15)) if loc else 0.0
        risk = round(min(1.0, 0.65 * cat_risk + 0.35 * obs_risk), 4)

        # 2. Functional importance (core category + relational centrality; down-rank shared footer/header & api-docs!)
        base_imp = _CRITICAL_FUNC_CATS.get(loc.functionality_category, 0.55) if loc else 0.5
        fn_low = (intent.functionality_name + " " + intent.target_route).lower()
        if any(k in fn_low for k in ("shared_form", "shared form", "newsletter", "api-docs", "swagger", "sitemap")):
            base_imp = min(base_imp, 0.30)
        rel_bonus = min(0.25, len(rel.connected_functionalities) * 0.06) if rel else 0.0
        importance = round(min(1.0, base_imp + rel_bonus), 4)

        # 3. Dual-RAG KB & Historical Defect relevance
        hits = self._kb_hits.get(f"{intent.functionality_id}:{intent.testing_category.value}") or []
        t_scores = [h.score for h in hits if h.entry.source == "testing_kb"]
        d_scores = [h.score for h in hits if h.entry.source != "testing_kb"]
        kb_rel = round(max(t_scores) if t_scores else (0.55 if intent.kb_references else 0.25), 4)
        hist_def = round(max(d_scores) if d_scores else 0.20, 4)

        # 4. Coverage gap & gentle scenario-aware novelty (NEVER starves untested scenarios in same category!)
        cell_key = (intent.functionality_id, intent.testing_category.value)
        exec_in_cell = self._executed_per_cell.get(cell_key, 0)
        cov_gap = round(1.0 if exec_in_cell == 0 else max(0.25, 1.0 / (1.0 + 0.5 * exec_in_cell)), 4)
        novelty = round(1.0 / (1.0 + 0.35 * exec_in_cell), 4)
        if intent.generation_source == "llm_assisted":
            novelty = round(min(1.0, novelty + 0.15), 4)

        # 5. Oracle confidence (highest oracle level in intent.oracles)
        max_oracle = max((_ORACLE_STRENGTH.get(o.oracle_level, 0.4) * o.confidence for o in intent.oracles), default=0.35)
        oracle_conf = round(max_oracle if intent.verification_mode == "assertive" else min(0.45, max_oracle), 4)

        # 6. Execution cost & state proximity
        cost_pen = round(min(1.0, (len(intent.steps) * 0.08 + len(intent.preconditions) * 0.12)), 4)
        state_prox = 1.0 if intent.target_route == self._current_route else 0.4

        # 7. Historical feedback (defect clustering + confirmation replay boost - inconclusive cooldown)
        hist_fb = round(
            self._defect_boost_funcs.get(intent.functionality_id, 0.0)
            + self._confirmation_boost_ids.get(intent.intent_id, 0.0)
            - self._inconclusive_penalties.get(intent.intent_id, 0.0),
            4,
        )

        # 8. Scenario-level redundancy penalty (ONLY penalizes verified/executed exact scenarios; preserves distinct untested scenarios!)
        redundancy = 0.0
        if intent.scenario_signature in self._verified_behavioral_sigs:
            redundancy = 1.0
        elif intent.scenario_signature in self._executed_sigs:
            redundancy = 0.75
        elif (intent.functionality_id, intent.testing_category.value, intent.technique) in self._passed_technique_keys:
            redundancy = 0.30

        w = self.weights
        if self.strategy == "risk_only":
            total = risk - redundancy
        elif self.strategy == "coverage_only":
            total = 0.6 * cov_gap + 0.4 * novelty - redundancy
        elif self.strategy == "random":
            total = self._rng.random() - redundancy
        else:
            total = (
                w.risk * risk
                + w.functional_importance * importance
                + w.kb_relevance * kb_rel
                + w.historical_defect_relevance * hist_def
                + w.coverage_gap * cov_gap
                + w.novelty * novelty
                + w.oracle_confidence * oracle_conf
                + w.state_proximity * state_prox
                + w.historical_feedback * hist_fb
                - w.execution_cost_penalty * cost_pen
                - redundancy
            )

        return PriorityBreakdownV5(
            risk=risk,
            functional_importance=importance,
            kb_relevance=kb_rel,
            historical_defect_relevance=hist_def,
            coverage_gap=cov_gap,
            novelty=novelty,
            oracle_confidence=oracle_conf,
            execution_cost_penalty=cost_pen,
            state_proximity=state_prox,
            historical_feedback=hist_fb,
            scenario_redundancy_penalty=redundancy,
            total_score=round(total, 4),
        )

    def rerank(self) -> list[TestIntentV5]:
        for intent in self.intents:
            pb = self._score_intent(intent)
            intent.priority = pb
            intent.ranking_rationale = (
                f"[{self.strategy}] score={pb.total_score:.3f} "
                f"(risk={pb.risk:.2f}, imp={pb.functional_importance:.2f}, kb={pb.kb_relevance:.2f}, "
                f"hist={pb.historical_defect_relevance:.2f}, gap={pb.coverage_gap:.2f}, oracle={pb.oracle_confidence:.2f}, "
                f"fb={pb.historical_feedback:+.2f}, red=-{pb.scenario_redundancy_penalty:.2f})"
            )
        self.intents.sort(
            key=lambda i: (1 if i.execution_status == "pending" else 0, i.priority.total_score),
            reverse=True,
        )
        return self.intents

    def select_next_test(self) -> TestIntentV5 | None:
        self.rerank()
        for intent in self.intents:
            if intent.execution_status == "pending" and intent.feasible:
                return intent
        return None

    def record_feedback(
        self,
        intent_id: str,
        verdict: Literal["passed", "validated_defect", "potential_defect", "inconclusive", "execution_failed", "blocked"],
        oracle_reason: str = "",
        reproduced_on_confirmation: bool = False,
        new_console_errors: list[str] | None = None,
    ) -> dict[str, Any]:
        """Continuous learning loop: updates scenario coverage, runtime memory, and defect KB without mutating Phase 1."""
        intent = next((i for i in self.intents if i.intent_id == intent_id), None)
        if intent is None:
            return {"updated": False, "reason": "intent_not_found"}

        intent.execution_status = "blocked" if verdict == "blocked" else "executed"
        intent.last_verdict = verdict
        self._current_route = intent.target_route

        rk = self.runtime_knowledge
        rk.updated_at = utc_now()

        # Separate execution attempts from verified behavioral coverage:
        # blocked / execution_failed / inconclusive do NOT increment verified behavioral coverage counters!
        spawned_confirmation_id: str | None = None
        action_taken = "recorded"

        if verdict == "passed":
            self._executed_sigs.add(intent.scenario_signature)
            if intent.verification_mode == "assertive":
                self._verified_behavioral_sigs.add(intent.scenario_signature)
                self._executed_per_cell[(intent.functionality_id, intent.testing_category.value)] += 1
            if intent.scenario_signature not in rk.executed_scenario_signatures:
                rk.executed_scenario_signatures.append(intent.scenario_signature)
            self._passed_technique_keys.add((intent.functionality_id, intent.testing_category.value, intent.technique))
            action_taken = "recorded_verified_pass_and_suppressed_equivalent_redundancy"
        elif verdict == "validated_defect":
            self._executed_sigs.add(intent.scenario_signature)
            self._verified_behavioral_sigs.add(intent.scenario_signature)
            self._executed_per_cell[(intent.functionality_id, intent.testing_category.value)] += 1
            if intent.scenario_signature not in rk.executed_scenario_signatures:
                rk.executed_scenario_signatures.append(intent.scenario_signature)
            learned, learn_msg = self.rag.learn_validated_defect(
                {
                    "intent_id": intent.intent_id,
                    "run_id": self.model.run_id,
                    "application_url": self.model.target_url,
                    "route": intent.target_route,
                    "functionality_name": intent.functionality_name,
                    "testing_category": intent.testing_category.value,
                    "technique": intent.technique,
                    "title": intent.title,
                    "verdict": verdict,
                    "oracle_reason": oracle_reason,
                    "reproduced_on_confirmation": reproduced_on_confirmation,
                    "new_console_errors": new_console_errors or [],
                }
            )
            if learned:
                rk.confirmed_defect_ids.append(intent.intent_id)
                self._defect_boost_funcs[intent.functionality_id] = min(1.0, self._defect_boost_funcs[intent.functionality_id] + 0.6)
                action_taken = f"learned_confirmed_defect({learn_msg})_and_boosted_sibling_scenarios"
            else:
                action_taken = f"defect_rejected_by_env_gate({learn_msg})"
        elif verdict == "potential_defect":
            rk.potential_defect_ids.append(intent.intent_id)
            # Automatically synthesize and enqueue a high-priority confirmation replay scenario!
            confirm_sig = f"confirm|{intent.scenario_signature}"
            if not any(i.scenario_signature == confirm_sig for i in self.intents):
                confirm_intent = intent.model_copy(
                    deep=True,
                    update={
                        "scenario_signature": confirm_sig,
                        "title": f"[Confirmation 2/2] {intent.title[:70]}",
                        "technique": "2/2 Defect Confirmation Replay",
                        "execution_status": "pending",
                        "last_verdict": None,
                    },
                )
                confirm_intent.intent_id = f"ti5_cfm_{intent.intent_id[-8:]}"
                self.intents.append(confirm_intent)
                self._confirmation_boost_ids[confirm_intent.intent_id] = 0.85
                spawned_confirmation_id = confirm_intent.intent_id
                action_taken = f"recorded_potential_defect_and_spawned_confirmation({confirm_intent.intent_id})"
            else:
                action_taken = "recorded_potential_defect_confirmation_already_queued"
        elif verdict in ("inconclusive", "execution_failed"):
            rk.inconclusive_intent_ids.append(intent.intent_id)
            self._inconclusive_penalties[intent.intent_id] = 0.5
            action_taken = "recorded_attempt_without_behavioral_coverage_and_downranked"
        elif verdict == "blocked":
            rk.deferred_intent_ids.append(intent.intent_id)
            action_taken = "deferred_blocked_intent_without_counting_coverage"

        rk.feedback_events.append(
            {
                "timestamp": rk.updated_at,
                "intent_id": intent.intent_id,
                "verdict": verdict,
                "spawned_confirmation_id": spawned_confirmation_id,
                "action_taken": action_taken,
            }
        )
        self.rerank()
        nxt_after = self.select_next_test()
        return {
            "updated": True,
            "action_taken": action_taken,
            "spawned_confirmation_id": spawned_confirmation_id,
            "next_best": nxt_after.intent_id if nxt_after else None,
        }

    def ingest_runtime_evidence(
        self,
        functionality_id: str,
        evidence_note: str,
        newly_observed_capabilities: list[str] | None = None,
        target_category: TestingCategory | None = None,
    ) -> dict[str, Any]:
        """Incremental runtime learning: updates RuntimeKnowledgeLayer, re-evaluates applicability & Dual-RAG,
        and generates new candidate scenarios without mutating the frozen Phase 1 baseline model.
        """
        ctx = self._ctx_by_fid.get(functionality_id)
        if ctx is None:
            return {"updated": False, "reason": "unknown_functionality_id", "new_intents": []}

        rk = self.runtime_knowledge
        rk.updated_at = utc_now()
        rk.newly_discovered_notes.append(f"[{functionality_id}] {evidence_note}")

        # Update in-memory runtime capability copy (frozen Phase 1 model remains untouched)
        for cap in newly_observed_capabilities or []:
            ctx.local.capabilities[cap] = True

        from .applicability import evaluate_applicability_for_context
        from .models import OracleLevel, OracleSpecV5, TestStepV5
        from .oracle_planner import validate_feasibility_and_oracles

        refreshed_app = evaluate_applicability_for_context(ctx)
        self.applicability_matrix = [r for r in self.applicability_matrix if r.functionality_id != functionality_id] + refreshed_app

        cat = target_category or TestingCategory.BUSINESS_LOGIC
        t_hits, d_hits = self.rag.retrieve(ctx, cat, top_k_testing=1, top_k_defects=1)
        kb_refs = [h.entry.entry_id for h in (t_hits + d_hits)]
        route = ctx.local.route_patterns[0] if ctx.local.route_patterns else "/"
        sig = f"runtime|{functionality_id}|{cat.value}|{len(rk.newly_discovered_notes)}"

        new_intent = TestIntentV5(
            scenario_signature=sig,
            title=f"[Runtime-Discovered] Verify {evidence_note[:55]} on {ctx.local.functionality_name}",
            functionality_id=functionality_id,
            functionality_name=ctx.local.functionality_name,
            testing_category=cat,
            generation_source="knowledge_driven",
            technique="Incremental Runtime Evidence Scenario",
            target_route=route,
            preconditions=list(ctx.local.preconditions),
            steps=[TestStepV5(step_index=1, action="navigate", target_route=route, note=evidence_note)],
            oracles=[
                OracleSpecV5(
                    oracle_level=OracleLevel.STATE_TRANSITION,
                    description=f"Verify newly discovered runtime behavior: {evidence_note[:140]}",
                    check_kind="runtime_discovered_state_check",
                    expected_signal="Expected behavior observed without console or 5xx errors",
                    evidence_refs=kb_refs + [functionality_id],
                )
            ],
            kb_references=kb_refs,
            evidence_refs=kb_refs + [functionality_id],
        )
        controls_by_id = {c.control_id: c for c in self.model.controls}
        validated = validate_feasibility_and_oracles(new_intent, ctx, controls_by_id, model=self.model)
        created_ids: list[str] = []
        if validated.feasible:
            self.intents.append(validated)
            self._confirmation_boost_ids[validated.intent_id] = 0.35
            created_ids.append(validated.intent_id)
        self.rerank()
        return {
            "updated": True,
            "kb_retrieved": kb_refs,
            "new_intents": created_ids,
            "next_best": (self.select_next_test().intent_id if self.select_next_test() else None),
        }

    def build_coverage_matrix(self) -> CoverageMatrixV5:
        """Build 3-level Coverage Matrix: Functionality -> Testing Category -> Test Scenario."""
        app_by_func: dict[str, list[CategoryApplicability]] = defaultdict(list)
        for row in self.applicability_matrix:
            app_by_func[row.functionality_id].append(row)

        intents_by_cell: dict[tuple[str, TestingCategory], list[TestIntentV5]] = defaultdict(list)
        for intent in self.intents:
            intents_by_cell[(intent.functionality_id, intent.testing_category)].append(intent)

        fn_summaries: list[FunctionalityCoverageSummary] = []
        total_applicable = 0

        for ctx in self.contexts:
            fid = ctx.local.functionality_id
            cat_rows: list[CategoryCoverageSummary] = []
            for arow in app_by_func.get(fid, []):
                if arow.applicability in ("applicable", "conditional"):
                    total_applicable += 1
                cell_intents = intents_by_cell.get((fid, arow.category), [])
                if arow.applicability == "not_applicable" and not cell_intents:
                    continue
                sc_recs = [
                    ScenarioRecord(
                        intent_id=i.intent_id,
                        scenario_signature=i.scenario_signature,
                        title=i.title,
                        generation_source=i.generation_source,
                        verification_mode=i.verification_mode,
                        execution_status=i.execution_status,
                        verdict=i.last_verdict,
                    )
                    for i in cell_intents
                ]
                attempts = sum(1 for i in cell_intents if i.execution_status in ("executed", "blocked") and i.last_verdict is not None)
                executed = sum(1 for i in cell_intents if i.execution_status == "executed")
                exp_cov = sum(1 for i in cell_intents if i.verification_mode == "exploratory_only" and i.last_verdict in ("passed", "validated_defect"))
                ver_cov = sum(1 for i in cell_intents if i.verification_mode == "assertive" and i.last_verdict in ("passed", "validated_defect"))
                fail_blk = sum(1 for i in cell_intents if i.last_verdict in ("execution_failed", "blocked"))
                cat_rows.append(
                    CategoryCoverageSummary(
                        category=arow.category,
                        applicability=arow.applicability,
                        execution_readiness=arow.execution_readiness,
                        generated=len(cell_intents),
                        attempts=attempts,
                        executed=executed,
                        exploratory_covered=exp_cov,
                        verified_behavioral_covered=ver_cov,
                        passed=sum(1 for i in cell_intents if i.last_verdict == "passed"),
                        validated_defects=sum(1 for i in cell_intents if i.last_verdict == "validated_defect"),
                        potential_defects=sum(1 for i in cell_intents if i.last_verdict == "potential_defect"),
                        inconclusive=sum(1 for i in cell_intents if i.last_verdict == "inconclusive"),
                        failed_or_blocked=fail_blk,
                        remaining=sum(1 for i in cell_intents if i.execution_status == "pending"),
                        scenarios=sc_recs,
                    )
                )
            fn_summaries.append(
                FunctionalityCoverageSummary(
                    functionality_id=fid,
                    functionality_name=ctx.local.functionality_name,
                    functionality_category=ctx.local.functionality_category,
                    categories=cat_rows,
                )
            )

        return CoverageMatrixV5(
            total_functionalities=len(self.contexts),
            total_applicable_cells=total_applicable,
            total_scenarios_generated=len(self.intents),
            total_attempts=sum(1 for i in self.intents if i.last_verdict is not None),
            total_scenarios_executed=sum(1 for i in self.intents if i.execution_status == "executed"),
            total_exploratory_covered=sum(1 for i in self.intents if i.verification_mode == "exploratory_only" and i.last_verdict in ("passed", "validated_defect")),
            total_verified_behavioral_covered=sum(1 for i in self.intents if i.verification_mode == "assertive" and i.last_verdict in ("passed", "validated_defect")),
            total_confirmed_defects=sum(1 for i in self.intents if i.last_verdict == "validated_defect"),
            functionalities=fn_summaries,
        )

    def export_plan(self) -> Phase2PlanV5:
        return Phase2PlanV5(
            baseline_run_id=self.model.run_id,
            target_url=self.model.target_url,
            mode=self.mode,
            strategy=self.strategy,
            global_context=self.global_ctx,
            applicability_matrix=self.applicability_matrix,
            ranked_intents=list(self.intents),
            rejected_intents=list(self.rejected_intents),
            coverage_matrix=self.build_coverage_matrix(),
            runtime_knowledge=self.runtime_knowledge,
            llm_refinement_summary=self.llm_summary,
        )
