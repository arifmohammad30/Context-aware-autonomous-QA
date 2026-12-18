"""Phase 3 Batch 3: Complete Closed-Loop Autonomous Testing Orchestrator.

Connects:
  Frozen Phase 1 (ApplicationModelV5)
    -> Phase 2 (AdaptivePhase2PlannerV5: 22-cat applicability + Dual-RAG + 10-factor ranking)
    -> Phase 3 (Phase3StepRunnerV5 + 7-level Oracle Evaluator + Single-Owner 2/2 Confirmation)
    -> Continuous Learning (record_feedback + duplicate-confirmation suppression +
       bounded prioritized ingest_runtime_evidence + optional non-blocking Neo4j sync)
    -> Next-Test Selection (genuine before-and-after ranking deltas under strict budgets).
"""

from __future__ import annotations

from collections import Counter
import time
from typing import Any

from ..browser import BrowserSessionV5
from ..llm import HybridLLMClient
from ..models import ApplicationModelV5
from ..neo4j_store import (
    load_validated_defects_for_origin,
    persist_phase2_plan_to_neo4j,
    persist_phase3_record_to_neo4j,
    persist_v5_model_to_neo4j,
)
from ..phase2.models import TestingCategory
from ..phase2.planner import AdaptivePhase2PlannerV5
from .confirmation import execute_and_validate_intent
from .models import (
    BudgetAccountingV5,
    ClosedLoopReportV5,
    ExecutionRecordV5,
    LoopBudgetsV5,
    LoopIterationTraceV5,
    Phase3ConfigV5,
    RankingSnapshotItem,
)
from .runner import Phase3StepRunnerV5


def _snapshot_top_pending(planner: AdaptivePhase2PlannerV5, top_k: int = 5) -> list[RankingSnapshotItem]:
    planner.rerank()
    pending = [i for i in planner.intents if i.execution_status == "pending" and i.feasible]
    return [
        RankingSnapshotItem(
            rank=idx,
            intent_id=ti.intent_id,
            title=ti.title[:90],
            category=ti.testing_category.value,
            score=round(float(ti.priority.total_score), 4),
            rationale=ti.ranking_rationale,
        )
        for idx, ti in enumerate(pending[:top_k], start=1)
    ]


def _diff_rankings(
    before: list[RankingSnapshotItem],
    after: list[RankingSnapshotItem],
    executed_id: str,
) -> list[str]:
    changes: list[str] = []
    b_map = {item.intent_id: item for item in before}
    for item in after:
        if item.intent_id == executed_id:
            continue
        prev = b_map.get(item.intent_id)
        if prev is None:
            changes.append(f"ENTERED top-5 at #{item.rank} (score={item.score:.3f}): {item.title[:65]}")
        else:
            d_rank = prev.rank - item.rank
            d_score = round(item.score - prev.score, 4)
            if d_rank != 0 or abs(d_score) >= 0.005:
                changes.append(
                    f"#{prev.rank}->#{item.rank} (score {prev.score:.3f}->{item.score:.3f}, {d_score:+.3f}): {item.title[:65]}"
                )
    return changes[:6]


def _coverage_counts(planner: AdaptivePhase2PlannerV5) -> dict[str, int]:
    cm = planner.build_coverage_matrix()
    return {
        "total_scenarios": cm.total_scenarios_generated,
        "attempts": cm.total_attempts,
        "executed": cm.total_scenarios_executed,
        "exploratory_covered": cm.total_exploratory_covered,
        "verified_behavioral_covered": cm.total_verified_behavioral_covered,
        "confirmed_defects": cm.total_confirmed_defects,
    }


class AutonomousClosedLoopV5:
    """End-to-end closed-loop orchestrator integrating Phase 1, Phase 2 Rev3, Phase 3, and optional Neo4j."""

    def __init__(
        self,
        model: ApplicationModelV5,
        phase3_config: Phase3ConfigV5 | None = None,
        budgets: LoopBudgetsV5 | None = None,
        strategy: str = "adaptive",
        planner: AdaptivePhase2PlannerV5 | None = None,
    ) -> None:
        self.model = model
        self.config = phase3_config or Phase3ConfigV5()
        self.budgets = budgets or LoopBudgetsV5()
        self.strategy = strategy
        self.planner = planner or AdaptivePhase2PlannerV5(
            model=model,
            mode=self.config.mode,
            strategy=strategy,  # type: ignore[arg-type]
        )
        self.runner = Phase3StepRunnerV5(model=model, config=self.config)
        self.llm_client: HybridLLMClient | None = (
            HybridLLMClient(
                model=self.config.llm_model,
                max_requests=max(1, self.budgets.max_llm_calls),
                timeout_s=20.0,
            )
            if self.config.mode == "hybrid" and self.budgets.max_llm_calls > 0
            else None
        )

    def _hydrate_cross_run_memory(self) -> list[dict[str, Any]]:
        """Optionally hydrate Layer-3 Historical Defect KB from prior-run Neo4j ValidatedDefectV5 nodes.

        Explicitly disabled when budgets.use_historical_memory=False so controlled baselines stay isolated.
        """
        if not self.budgets.use_historical_memory:
            return []
        prior_defects = load_validated_defects_for_origin(
            self.model.target_url,
            exclude_run_id=self.model.run_id,
            limit=15,
        )
        hydrated: list[dict[str, Any]] = []
        fn_by_name = {f.name.lower(): f.functionality_id for f in self.model.functionalities}
        for d in prior_defects:
            ok, msg = self.planner.rag.learn_validated_defect(d)
            # Apply gentle historical-risk signal on matching functionality so prior validated bugs inform prioritization
            fid = fn_by_name.get(str(d.get("functionality_name", "")).lower())
            if fid:
                self.planner._defect_boost_funcs[fid] = min(
                    0.5, self.planner._defect_boost_funcs.get(fid, 0.0) + 0.35
                )
            hydrated.append({**d, "hydrated_into_rag": ok, "hydration_note": msg, "matched_functionality_id": fid})
        if hydrated:
            self.planner.rerank()
        return hydrated

    async def run(self) -> ClosedLoopReportV5:
        t_loop = time.perf_counter()

        # 1. Build initial Phase 2 plan if not already built
        if not self.planner.intents:
            plan = await self.planner.build_initial_plan()
        else:
            plan = self.planner.export_plan()

        # 2. Optional cross-run historical defect hydration (isolated from controlled baselines)
        hydrated_history = self._hydrate_cross_run_memory()

        # 3. Optional non-blocking Neo4j persistence of Phase 1 + Phase 2 baseline
        neo4j_status: dict[str, Any] = {"enabled": self.budgets.persist_neo4j}
        if self.budgets.persist_neo4j:
            neo4j_status["phase1"] = persist_v5_model_to_neo4j(self.model)
            neo4j_status["phase2"] = persist_phase2_plan_to_neo4j(plan)
            neo4j_status["phase3_records_saved"] = 0

        total_budget = BudgetAccountingV5()
        verdict_counts: Counter[str] = Counter()
        fail_counts: Counter[str] = Counter()
        records: list[ExecutionRecordV5] = []
        traces: list[LoopIterationTraceV5] = []
        all_discoveries: list[dict[str, Any]] = []
        disc_count_per_func: Counter[str] = Counter()
        termination_reason = "iteration_budget_reached"

        session = BrowserSessionV5(self.model.target_url, headless=self.config.headless)
        await session.start()
        try:
            for it_idx in range(1, self.budgets.max_iterations + 1):
                elapsed_s = time.perf_counter() - t_loop
                if elapsed_s >= self.budgets.max_total_duration_seconds:
                    termination_reason = "duration_budget_reached"
                    break
                if total_budget.browser_actions_executed >= self.budgets.max_browser_actions:
                    termination_reason = "action_budget_reached"
                    break

                top_before = _snapshot_top_pending(self.planner, top_k=5)
                selected = self.planner.select_next_test()
                if selected is None:
                    termination_reason = "queue_exhausted"
                    break

                selected_score_before = round(float(selected.priority.total_score), 4)

                # Enforce remaining confirmation & LLM budgets dynamically
                rem_cfm = max(0, self.budgets.max_confirmation_replays - total_budget.confirmation_replays)
                rem_llm = max(0, self.budgets.max_llm_calls - total_budget.llm_calls)
                iter_cfg = self.config.model_copy(update={"max_confirmation_replays": min(1, rem_cfm)})
                iter_llm = self.llm_client if rem_llm > 0 else None

                rec = await execute_and_validate_intent(
                    runner=self.runner,
                    session=session,
                    intent=selected,
                    plan_id=plan.plan_id,
                    config=iter_cfg,
                    llm_client=iter_llm,
                )
                records.append(rec)
                verdict_counts[rec.verdict] += 1
                if rec.failure_class != "none":
                    fail_counts[rec.failure_class] += 1

                # Accumulate strict budget accounting
                b = rec.observation.budget
                total_budget.browser_actions_executed += b.browser_actions_executed
                total_budget.navigations_executed += b.navigations_executed
                total_budget.execution_attempts += b.execution_attempts
                total_budget.confirmation_replays += b.confirmation_replays
                total_budget.llm_calls += b.llm_calls
                total_budget.setup_ms = round(total_budget.setup_ms + b.setup_ms, 2)
                total_budget.steps_ms = round(total_budget.steps_ms + b.steps_ms, 2)
                total_budget.observation_ms = round(total_budget.observation_ms + b.observation_ms, 2)

                # Record feedback into Phase 2 planner (updates coverage, Defect KB, sibling boost & reranks)
                fb = self.planner.record_feedback(
                    intent_id=selected.intent_id,
                    verdict=rec.verdict,
                    oracle_reason=rec.oracle_reason,
                    reproduced_on_confirmation=bool(rec.confirmation.reproduced),
                    new_console_errors=list(rec.observation.page_errors) + list(rec.observation.console_errors),
                )

                # Single-owner confirmation discipline: suppress duplicate Phase 2 [Confirmation 2/2] spawn
                # when Phase 3 already executed inline confirmation for this intent!
                suppressed_cfm_id: str | None = None
                spawned_id = fb.get("spawned_confirmation_id")
                if spawned_id and rec.confirmation.attempted:
                    for ti in self.planner.intents:
                        if ti.intent_id == spawned_id:
                            ti.execution_status = "deferred"
                            suppressed_cfm_id = spawned_id
                            break

                # Grounded Runtime Knowledge Discovery (never contaminate from blocked/failed plans!)
                iter_discoveries: list[dict[str, Any]] = []
                if rec.verdict not in ("blocked", "execution_failed"):
                    fid = selected.functionality_id
                    candidates_disc: list[tuple[str, str, list[str], TestingCategory]] = []
                    for nr in rec.observation.newly_observed_routes:
                        candidates_disc.append(("new_route", f"Newly discovered runtime route {nr}", ["has_multi_route_flow"], TestingCategory.NAVIGATION))
                    for na in rec.observation.newly_observed_apis:
                        candidates_disc.append(("new_api", f"Newly observed runtime API {na}", ["has_api"], TestingCategory.ASYNCHRONOUS))

                    for kind, note, caps, cat in candidates_disc:
                        if disc_count_per_func[fid] >= self.budgets.max_runtime_discoveries_per_func:
                            break
                        ing = self.planner.ingest_runtime_evidence(
                            functionality_id=fid,
                            evidence_note=note,
                            newly_observed_capabilities=caps,
                            target_category=cat,
                        )
                        if ing.get("updated"):
                            disc_count_per_func[fid] += 1
                            entry = {
                                "iteration": it_idx,
                                "functionality_id": fid,
                                "kind": kind,
                                "note": note,
                                "new_intents": ing.get("new_intents", []),
                                "kb_retrieved": ing.get("kb_retrieved", []),
                            }
                            iter_discoveries.append(entry)
                            all_discoveries.append(entry)

                # Optional non-blocking Neo4j sync for this execution record & discoveries
                if self.budgets.persist_neo4j:
                    p3_res = persist_phase3_record_to_neo4j(rec, self.model.target_url, runtime_discoveries=iter_discoveries)
                    if p3_res.get("saved"):
                        neo4j_status["phase3_records_saved"] = int(neo4j_status.get("phase3_records_saved", 0)) + 1

                top_after = _snapshot_top_pending(self.planner, top_k=5)
                ranking_changes = _diff_rankings(top_before, top_after, selected.intent_id)
                cov_after = _coverage_counts(self.planner)

                traces.append(
                    LoopIterationTraceV5(
                        iteration=it_idx,
                        selected_intent_id=selected.intent_id,
                        selected_title=selected.title[:100],
                        selected_score_before=selected_score_before,
                        verdict=rec.verdict,
                        failure_class=rec.failure_class,
                        feedback_action=str(fb.get("action_taken", "")),
                        suppressed_duplicate_confirmation_id=suppressed_cfm_id,
                        runtime_discoveries_ingested=iter_discoveries,
                        top_before=top_before,
                        top_after=top_after,
                        ranking_changes=ranking_changes,
                        coverage_after=cov_after,
                    )
                )
        finally:
            await session.close()

        total_budget.total_ms = round((time.perf_counter() - t_loop) * 1000.0, 2)
        return ClosedLoopReportV5(
            baseline_run_id=self.model.run_id,
            plan_id=plan.plan_id,
            target_url=self.model.target_url,
            mode=self.config.mode,
            strategy=self.strategy,
            termination_reason=termination_reason,
            iterations_completed=len(records),
            verdict_counts=dict(verdict_counts),
            failure_class_counts=dict(fail_counts),
            hydrated_historical_defects=hydrated_history,
            iteration_traces=traces,
            records=records,
            runtime_discoveries=all_discoveries,
            final_coverage_summary=_coverage_counts(self.planner),
            neo4j_status=neo4j_status,
            total_budget=total_budget,
        )
