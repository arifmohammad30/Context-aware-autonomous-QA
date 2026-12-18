from __future__ import annotations

import argparse
import asyncio
import pathlib

from .explorer import WorkflowExplorerV5
from .models import ApplicationModelV5, ExplorationBudgets, ExplorationConfig
from .neo4j_store import persist_v5_model_to_neo4j


def format_cli_summary(model: ApplicationModelV5, out_file: pathlib.Path) -> str:
    """Generate CLI summary strictly from the persisted ApplicationModelV5 so CLI and JSON always match."""
    c = model.coverage
    t = model.timing
    p2 = model.phase2_readiness
    llm_ok = sum(1 for inv in model.llm_invocations if inv.accepted)
    llm_fail = sum(1 for inv in model.llm_invocations if inv.status != "succeeded")
    lines = [
        f"Run ID: {model.run_id} | Mode: {model.mode} | Auth: {model.auth_scope} | Termination: {model.termination_reason} ({model.duration_seconds:.2f}s)",
        f"Summary: {model.summary}",
        (
            f"Structure -> Routes: {c.routes_visited}/{c.routes_discovered} ({c.route_coverage*100:.1f}%) | "
            f"Templates: {c.templates_discovered} | SubStates: {c.substates_discovered} | "
            f"Functionalities: {len(model.functionalities)}"
        ),
        (
            f"Knowledge -> Entities: {len(model.entities)} | Relationships: {len(model.entity_relationships)} | "
            f"Rules: {len(model.business_rules)} | APIs: {c.api_endpoints_discovered} | "
            f"Workflows: {len(model.workflows)} (completed={c.workflows_completed}, partial={c.workflows_partial}, blocked={c.workflows_blocked})"
        ),
        (
            f"Actions -> Attempted: {c.actions_attempted} | Succeeded: {c.actions_succeeded} | "
            f"Failed: {c.actions_failed} | Blocked: {c.actions_blocked}"
        ),
        (
            f"Coverage -> Unique Controls: {c.unique_control_coverage*100:.1f}% ({c.unique_controls_executed}/{c.unique_controls_authorized}) | "
            f"State-Actions: {c.state_action_coverage*100:.1f}% ({c.state_actions_executed}/{c.state_actions_authorized})"
        ),
        (
            f"LLM -> Requests: {model.llm_requests} | Invocations: {len(model.llm_invocations)} "
            f"(accepted={llm_ok}, errors={llm_fail}) | LLM Time: {t.llm_seconds:.2f}s"
        ),
        (
            f"Timing -> perceive={t.perception_seconds:.1f}s nav={t.navigation_seconds:.1f}s "
            f"interact={t.interaction_seconds:.1f}s restore={t.restoration_seconds:.1f}s "
            f"llm={t.llm_seconds:.1f}s synth={t.synthesis_seconds:.1f}s"
        ),
        (
            f"Phase 2 Readiness -> ready={p2.ready_count} partial={p2.partial_count} "
            f"limited={p2.limited_count} blocked={p2.blocked_count} | P2 opportunities={len(p2.phase2_testing_opportunities)}"
        ),
        f"Saved model: {out_file}",
    ]
    return "\n".join(lines)


def cli() -> None:
    parser = argparse.ArgumentParser(description="QA-Engine V5 Phase 1 Autonomous Application Modeling")
    parser.add_argument("url", help="Target web application URL")
    parser.add_argument("--mode", choices=["deterministic", "hybrid"], default="hybrid")
    parser.add_argument("--max-actions", type=int, default=60)
    parser.add_argument("--max-duration", type=float, default=90.0)
    parser.add_argument("--max-templates", type=int, default=50)
    parser.add_argument("--max-substates", type=int, default=100)
    parser.add_argument("--max-repeat-samples", type=int, default=2)
    parser.add_argument("--user", dest="username", type=str, default=None, help="Optional test account username/email")
    parser.add_argument("--pass", dest="password", type=str, default=None, help="Optional test account password")
    parser.add_argument("--model", dest="llm_model", type=str, default=None, help="Optional LLM model override")
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--neo4j", action="store_true")
    parser.add_argument("--out", type=str, default=None)
    args = parser.parse_args()

    auth_creds = {"username": args.username, "password": args.password} if (args.username or args.password) else None
    cfg = ExplorationConfig(
        target_url=args.url,
        mode=args.mode,
        headless=not args.headed,
        auth_credentials=auth_creds,
        llm_model=args.llm_model,
        budgets=ExplorationBudgets(
            max_actions=args.max_actions,
            max_duration_seconds=args.max_duration,
            max_templates=args.max_templates,
            max_substates=args.max_substates,
            max_repeat_samples=args.max_repeat_samples,
        ),
    )
    model = asyncio.run(WorkflowExplorerV5(cfg).run())

    out_dir = pathlib.Path(__file__).resolve().parent.parent / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = pathlib.Path(args.out) if args.out else (out_dir / f"{model.run_id}.json")
    out_file.write_text(model.model_dump_json(indent=2), encoding="utf-8")

    # Reload from persisted JSON to guarantee 100% CLI-to-JSON consistency
    persisted = ApplicationModelV5.model_validate_json(out_file.read_text(encoding="utf-8"))
    print(format_cli_summary(persisted, out_file))
    if args.neo4j:
        print("Neo4j:", persist_v5_model_to_neo4j(persisted))


if __name__ == "__main__":
    cli()
