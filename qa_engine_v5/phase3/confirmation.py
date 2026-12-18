"""Phase 3 Batch 2: Controlled 2/2 Defect Confirmation Gate & Application-Level Attribution.

Ensures defect validation establishes:
- Valid prerequisites and comparable execution conditions (fresh Playwright browser context).
- Exact fault-signature reproducibility (2/2 match on 5xx endpoint, JS exception, or failed oracle).
- Honest uncertainty retention when server-side state mutations prevent full isolation.
- Single-owner confirmation (`confirmation_source="inline_phase3"`) so Phase 2 & Phase 3 never
  schedule duplicate confirmation loops.
"""

from __future__ import annotations

import time

from ..browser import BrowserSessionV5
from ..llm import HybridLLMClient
from ..phase2.models import TestIntentV5
from .models import (
    ConfirmationResult,
    ExecutionRecordV5,
    Phase3ConfigV5,
    VerdictV5,
)
from .oracle_evaluator import evaluate_intent_oracles
from .runner import Phase3StepRunnerV5


def _signatures_match(sig1: str, sig2: str) -> bool:
    """Compare normalized fault signatures between initial execution and confirmation replay."""
    if not sig1 or not sig2:
        return False
    if sig1 == sig2:
        return True
    p1 = sig1.split(":", 2)
    p2 = sig2.split(":", 2)
    if len(p1) >= 2 and len(p2) >= 2 and p1[0] == p2[0]:
        if p1[0] == "http_5xx":
            return p1[1] == p2[1]
        if p1[0] == "oracle_failed":
            return p1[1] == p2[1]
        if p1[0] in ("js_exception", "console_error"):
            return p1[1][:45] == p2[1][:45]
    return False


async def execute_and_validate_intent(
    runner: Phase3StepRunnerV5,
    session: BrowserSessionV5,
    intent: TestIntentV5,
    plan_id: str,
    config: Phase3ConfigV5,
    llm_client: HybridLLMClient | None = None,
) -> ExecutionRecordV5:
    """Execute one TestIntentV5, evaluate all 7-level oracles, and run 2/2 confirmation if defective."""
    obs = await runner.execute_intent_in_session(session, intent, is_confirmation_replay=False)
    verdict, fail_cls, oracle_reason, oracle_results, env_errors, fault_sig = await evaluate_intent_oracles(
        intent=intent,
        obs=obs,
        mode=config.mode,
        llm_client=llm_client,
    )

    confirmation = ConfirmationResult(attempted=False, fault_signature=fault_sig)
    already_confirmation_intent = intent.title.startswith("[Confirmation 2/2]")
    should_confirm = (
        verdict in ("validated_defect", "potential_defect")
        and bool(fault_sig)
        and config.max_confirmation_replays > 0
        and not already_confirmation_intent
    )

    final_verdict: VerdictV5 = verdict
    final_reason = oracle_reason

    if should_confirm:
        t_cfm = time.perf_counter()
        confirmation.attempted = True
        confirmation.confirmation_source = "inline_phase3"
        try:
            obs2 = await runner.execute_intent_in_session(session, intent, is_confirmation_replay=True)
            v2, _, reason2, _, _, sig2 = await evaluate_intent_oracles(
                intent=intent,
                obs=obs2,
                mode=config.mode,
                llm_client=llm_client,
            )
            replay_ms = round((time.perf_counter() - t_cfm) * 1000.0, 2)
            confirmation.replay_timing_ms = replay_ms

            # Merge replay budget into primary observation budget for honest cost accounting
            obs.budget.confirmation_replays += 1
            obs.budget.browser_actions_executed += obs2.budget.browser_actions_executed
            obs.budget.navigations_executed += obs2.budget.navigations_executed
            obs.budget.llm_calls += obs2.budget.llm_calls
            obs.budget.total_ms = round(obs.budget.total_ms + obs2.budget.total_ms, 2)

            if obs.server_state_mutated or obs2.server_state_mutated:
                confirmation.server_state_caveat = (
                    "Mutating HTTP 2xx request observed; fresh browser context isolates client state only, "
                    "not external server database state."
                )

            comparable = obs2.runner_status == "completed"
            reproduced = comparable and v2 in ("validated_defect", "potential_defect") and _signatures_match(fault_sig, sig2)

            if reproduced and not (obs.server_state_mutated and fault_sig.startswith("oracle_failed:")):
                confirmation.reproduced = True
                # Only promote to validated_defect for hard defect classes (5xx, JS exception, or failed behavioral oracle);
                # generic non-exception console resource messages remain potential_defect even when repeated.
                if fault_sig.startswith("console_error:"):
                    final_verdict = "potential_defect"
                    confirmation.attribution_summary = (
                        f"Reproduced non-exception console message (2/2) on {intent.target_route}; "
                        f"retained as potential_defect (not a confirmed JS exception or 5xx crash) -> {fault_sig}"
                    )
                    final_reason = f"{oracle_reason} [Reproduced 2/2 non-exception console -> potential_defect]"
                else:
                    final_verdict = "validated_defect"
                    confirmation.attribution_summary = (
                        f"Confirmed reproducible (2/2 in fresh browser context) on {intent.target_route} "
                        f"[{intent.functionality_name} / {intent.testing_category.value}] -> {fault_sig}"
                    )
                    final_reason = f"{oracle_reason} [Confirmed 2/2 in fresh context]"
            elif reproduced and obs.server_state_mutated:
                # Server-side state could not be isolated for a behavioral oracle: retain uncertainty!
                confirmation.reproduced = True
                final_verdict = "potential_defect"
                confirmation.attribution_summary = (
                    f"Reproduced (2/2) on {intent.target_route}, but server-side state mutation prevented "
                    f"isolated state guarantee; retained as potential_defect."
                )
                final_reason = f"{oracle_reason} [Reproduced 2/2 with server-state caveat -> potential_defect]"
            else:
                confirmation.reproduced = False
                final_verdict = "potential_defect"
                confirmation.attribution_summary = (
                    f"Not reproduced on fresh-context confirmation replay (1/2; replay verdict={v2}: {reason2[:90]}); "
                    f"downgraded to potential_defect."
                )
                final_reason = f"{oracle_reason} [Not reproduced 1/2 -> potential_defect]"
        except Exception as exc:
            confirmation.reproduced = False
            confirmation.replay_timing_ms = round((time.perf_counter() - t_cfm) * 1000.0, 2)
            final_verdict = "potential_defect"
            confirmation.attribution_summary = f"Confirmation replay failed ({str(exc)[:100]}); retained as potential_defect."
            final_reason = f"{oracle_reason} [Confirmation replay error -> potential_defect]"

    return ExecutionRecordV5(
        baseline_run_id=runner.model.run_id,
        plan_id=plan_id,
        intent_id=intent.intent_id,
        scenario_signature=intent.scenario_signature,
        title=intent.title,
        functionality_id=intent.functionality_id,
        functionality_name=intent.functionality_name,
        testing_category=intent.testing_category.value,
        verification_mode=intent.verification_mode,
        verdict=final_verdict,
        failure_class=fail_cls,
        oracle_reason=final_reason,
        oracle_results=oracle_results,
        filtered_environmental_errors=env_errors,
        confirmation=confirmation,
        observation=obs,
    )
