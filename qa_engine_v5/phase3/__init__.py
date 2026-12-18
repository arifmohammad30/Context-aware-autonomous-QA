"""QA-Engine V5 Phase 3: Deterministic Execution, Behavioral Oracles & Closed-Loop Validation."""

from .confirmation import execute_and_validate_intent
from .loop import AutonomousClosedLoopV5
from .models import (
    ActionOutcomeStatus,
    BudgetAccountingV5,
    ClosedLoopReportV5,
    ConfirmationResult,
    ExecutionFailureClass,
    ExecutionRecordV5,
    LoopBudgetsV5,
    LoopIterationTraceV5,
    OracleEvaluationResult,
    Phase3ConfigV5,
    RankingSnapshotItem,
    RuntimeDOMSnapshot,
    RuntimeObservationBundle,
    StepExecutionResult,
)
from .oracle_evaluator import (
    DifferentialSignals,
    classify_runtime_errors,
    evaluate_intent_oracles,
    extract_differential_signals,
)
from .runner import Phase3StepRunnerV5, resolve_locator_specs, resolve_target_url, sanitize_input_value

__all__ = [
    "ActionOutcomeStatus",
    "AutonomousClosedLoopV5",
    "BudgetAccountingV5",
    "ClosedLoopReportV5",
    "ConfirmationResult",
    "DifferentialSignals",
    "ExecutionFailureClass",
    "ExecutionRecordV5",
    "LoopBudgetsV5",
    "LoopIterationTraceV5",
    "OracleEvaluationResult",
    "Phase3ConfigV5",
    "Phase3StepRunnerV5",
    "RankingSnapshotItem",
    "RuntimeDOMSnapshot",
    "RuntimeObservationBundle",
    "StepExecutionResult",
    "classify_runtime_errors",
    "evaluate_intent_oracles",
    "execute_and_validate_intent",
    "extract_differential_signals",
    "resolve_locator_specs",
    "resolve_target_url",
    "sanitize_input_value",
]
