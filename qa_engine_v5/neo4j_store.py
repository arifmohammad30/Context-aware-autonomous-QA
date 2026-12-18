"""QA-Engine V5 Cross-Phase Neo4j Knowledge Graph Store (Schema 5.3.0).

JSON-first, optional non-blocking persistence connecting:
- Phase 1: All 16 application modeling categories (Application, Run, Templates, SubStates,
  CausalTransitions, Controls, Forms, Functionalities, Workflows, Entities & Relationships,
  BusinessRules, ApiEndpoints, RiskIndicators, NFRObservations, CoverageBoundaries, Audit/Readiness).
- Phase 2: TestPlanV5, TestIntentV5, KBEntryV5 references, priority scores & ranking rationales.
- Phase 3: ExecutionRecordV5, OracleResultV5, Confirmation evidence, RuntimeDiscoveryV5,
  and cross-run ValidatedDefectV5 memory linked to ApplicationV5(origin).

All writes are idempotent (MERGE on run-namespaced node_key), isolated per run_id,
constraint-backed, and verified via readback counts.
"""

from __future__ import annotations

import json
import os
import pathlib
from typing import Any

from .browser import origin_of
from .models import ApplicationModelV5

SCHEMA_VERSION = "5.3.0"

_CONSTRAINT_STATEMENTS = [
    "CREATE CONSTRAINT v5_app_origin IF NOT EXISTS FOR (n:ApplicationV5) REQUIRE n.origin IS UNIQUE",
    "CREATE CONSTRAINT v5_run_id IF NOT EXISTS FOR (n:ExplorationRunV5) REQUIRE n.run_id IS UNIQUE",
    "CREATE CONSTRAINT v5_tpl_key IF NOT EXISTS FOR (n:PageTemplateV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_sub_key IF NOT EXISTS FOR (n:BehavioralSubStateV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_ctl_key IF NOT EXISTS FOR (n:ControlV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_frm_key IF NOT EXISTS FOR (n:FormV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_fn_key IF NOT EXISTS FOR (n:FunctionalityV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_wf_key IF NOT EXISTS FOR (n:WorkflowV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_ent_key IF NOT EXISTS FOR (n:DomainEntityV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_rule_key IF NOT EXISTS FOR (n:BusinessRuleV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_api_key IF NOT EXISTS FOR (n:ApiEndpointV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_risk_key IF NOT EXISTS FOR (n:RiskIndicatorV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_nfr_key IF NOT EXISTS FOR (n:NFRObservationV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_bnd_key IF NOT EXISTS FOR (n:CoverageBoundaryV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_plan_id IF NOT EXISTS FOR (n:TestPlanV5) REQUIRE n.plan_id IS UNIQUE",
    "CREATE CONSTRAINT v5_intent_key IF NOT EXISTS FOR (n:TestIntentV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_kb_id IF NOT EXISTS FOR (n:KBEntryV5) REQUIRE n.entry_id IS UNIQUE",
    "CREATE CONSTRAINT v5_exec_key IF NOT EXISTS FOR (n:ExecutionRecordV5) REQUIRE n.node_key IS UNIQUE",
    "CREATE CONSTRAINT v5_defect_key IF NOT EXISTS FOR (n:ValidatedDefectV5) REQUIRE n.defect_key IS UNIQUE",
    "CREATE CONSTRAINT v5_rdisc_key IF NOT EXISTS FOR (n:RuntimeDiscoveryV5) REQUIRE n.node_key IS UNIQUE",
]


def _read_env_file(path: pathlib.Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except Exception:
        pass
    return out


def load_neo4j_settings() -> dict[str, str]:
    """Load Neo4j connection settings from os.environ -> QA-Engine-V5/.env -> QA-Engine/.env (read-only)."""
    v5_root = pathlib.Path(__file__).resolve().parent.parent
    v5_env = _read_env_file(v5_root / ".env")
    v4_env = _read_env_file(v5_root.parent / "QA-Engine" / ".env")

    def _get(key: str, default: str = "") -> str:
        return (os.environ.get(key) or v5_env.get(key) or v4_env.get(key) or default).strip()

    return {
        "uri": _get("NEO4J_URI", "bolt://127.0.0.1:7687"),
        "user": _get("NEO4J_USER", "neo4j"),
        "password": _get("NEO4J_PASSWORD", ""),
        "database": _get("NEO4J_DATABASE", "neo4j"),
    }


def _nk(run_id: str, item_id: str) -> str:
    return f"{run_id}:{item_id}"


def _open_driver(cfg: dict[str, str]) -> tuple[Any | None, str | None]:
    if not cfg.get("uri") or not cfg.get("password"):
        return None, "NEO4J_URI or NEO4J_PASSWORD not configured"
    try:
        from neo4j import GraphDatabase  # type: ignore
    except ImportError:
        return None, "neo4j python driver not installed"
    try:
        driver = GraphDatabase.driver(cfg["uri"], auth=(cfg["user"], cfg["password"]), connection_timeout=5)
        driver.verify_connectivity()
        return driver, None
    except Exception as exc:
        return None, f"Neo4j unreachable ({type(exc).__name__}: {str(exc)[:120]})"


def _ensure_constraints(sess: Any) -> None:
    for stmt in _CONSTRAINT_STATEMENTS:
        try:
            sess.run(stmt)
        except Exception:
            pass


def persist_v5_model_to_neo4j(model: ApplicationModelV5) -> dict[str, Any]:
    """Persist all 16 Phase 1 V5 application modeling categories idempotently with readback verification."""
    cfg = load_neo4j_settings()
    driver, err = _open_driver(cfg)
    if driver is None:
        return {"saved": False, "run_id": model.run_id, "schema_version": SCHEMA_VERSION, "reason": err}

    run_id = model.run_id
    app_origin = origin_of(model.target_url) or model.target_url
    expected = {
        "templates": len(model.templates),
        "substates": len(model.substates),
        "controls": len(model.controls),
        "forms": len(model.forms),
        "functionalities": len(model.functionalities),
        "workflows": len(model.workflows),
        "entities": len(model.entities),
        "business_rules": len(model.business_rules),
        "api_endpoints": len(model.api_endpoints),
        "risk_indicators": len(model.risk_indicators),
        "nfr_observations": len(model.non_functional_observations),
        "coverage_boundaries": len(model.coverage_boundaries),
    }

    try:
        with driver.session(database=cfg["database"]) as sess:
            _ensure_constraints(sess)

            # 1. Application + ExplorationRun (with coverage, 16-category audit & readiness metadata)
            sess.run(
                """
                MERGE (app:ApplicationV5 {origin: $origin})
                SET app.latest_url = $url, app.domain = $domain, app.architecture = $arch
                MERGE (r:ExplorationRunV5 {run_id: $run_id})
                SET r.schema_version = $sv,
                    r.target_url = $url,
                    r.origin = $origin,
                    r.mode = $mode,
                    r.auth_scope = $auth_scope,
                    r.domain = $domain,
                    r.architecture = $arch,
                    r.summary = $summary,
                    r.termination_reason = $term,
                    r.duration_seconds = $dur,
                    r.started_at = $started_at,
                    r.coverage_json = $cov_json,
                    r.audit16_json = $audit_json,
                    r.readiness_json = $ready_json
                MERGE (app)-[:HAS_RUN]->(r)
                """,
                origin=app_origin,
                run_id=run_id,
                sv=SCHEMA_VERSION,
                url=model.target_url,
                mode=model.mode,
                auth_scope=model.auth_scope,
                domain=model.domain,
                arch=model.architecture,
                summary=model.summary[:500],
                term=model.termination_reason,
                dur=float(model.duration_seconds),
                started_at=model.started_at,
                cov_json=model.coverage.model_dump_json(),
                audit_json=json.dumps([a.model_dump() for a in model.knowledge_audit_16]),
                ready_json=model.phase2_readiness.model_dump_json(),
            )

            # 2. PageTemplates
            if model.templates:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (t:PageTemplateV5 {node_key: row.nk})
                    SET t.run_id = $run_id, t.template_id = row.tid, t.route_pattern = row.rp,
                        t.representative_url = row.url, t.title = row.title,
                        t.primary_heading = row.heading, t.auth_state = row.auth,
                        t.visit_count = row.vc
                    MERGE (r)-[:HAS_TEMPLATE]->(t)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, t.template_id),
                            "tid": t.template_id,
                            "rp": t.route_pattern,
                            "url": t.representative_url,
                            "title": t.title[:160],
                            "heading": t.primary_heading[:120],
                            "auth": t.auth_state,
                            "vc": t.visit_count,
                        }
                        for t in model.templates
                    ],
                )

            # 3. BehavioralSubStates
            if model.substates:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (t:PageTemplateV5 {node_key: row.tpl_nk})
                    MERGE (s:BehavioralSubStateV5 {node_key: row.nk})
                    SET s.run_id = $run_id, s.substate_id = row.sid, s.route_pattern = row.rp,
                        s.auth_state = row.auth, s.active_overlay_kind = row.ov,
                        s.has_blocking_modal = row.modal, s.api_status_bucket = row.bucket,
                        s.depth = row.depth
                    MERGE (t)-[:HAS_SUBSTATE]->(s)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, s.substate_id),
                            "tpl_nk": _nk(run_id, s.template_id),
                            "sid": s.substate_id,
                            "rp": s.route_pattern,
                            "auth": s.auth_state,
                            "ov": s.active_overlay_kind or "",
                            "modal": s.has_blocking_modal,
                            "bucket": s.api_status_bucket,
                            "depth": s.depth,
                        }
                        for s in model.substates
                    ],
                )

            # 4. CausalTransitions (idempotent MERGE on transition_id)
            if model.transitions:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (s1:BehavioralSubStateV5 {node_key: row.from_nk})
                    MATCH (s2:BehavioralSubStateV5 {node_key: row.to_nk})
                    MERGE (s1)-[tr:CAUSAL_TRANSITION {transition_id: row.tid, run_id: $run_id}]->(s2)
                    SET tr.control_id = row.cid, tr.control_label = row.lbl,
                        tr.action_type = row.atype, tr.outcome = row.outcome,
                        tr.is_mutating = row.mut, tr.apis = row.apis
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "from_nk": _nk(run_id, tr.from_substate_id),
                            "to_nk": _nk(run_id, tr.to_substate_id),
                            "tid": tr.transition_id,
                            "cid": tr.control_id,
                            "lbl": tr.control_label[:120],
                            "atype": tr.action_type.value,
                            "outcome": tr.outcome,
                            "mut": tr.is_mutating,
                            "apis": [f"{e.method} {e.endpoint_pattern} ({e.status_code})" for e in tr.api_exchanges[:5]],
                        }
                        for tr in model.transitions
                    ],
                )

            # 5. Controls
            if model.controls:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (c:ControlV5 {node_key: row.nk})
                    SET c.run_id = $run_id, c.control_id = row.cid, c.label = row.lbl,
                        c.role = row.role, c.tag = row.tag, c.action_type = row.atype,
                        c.region = row.region, c.readiness_status = row.ready,
                        c.executed = row.exec, c.mutation_risk = row.risk
                    MERGE (r)-[:HAS_CONTROL]->(c)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, c.control_id),
                            "cid": c.control_id,
                            "lbl": c.label[:120],
                            "role": c.role,
                            "tag": c.tag,
                            "atype": c.action_type.value,
                            "region": c.region,
                            "ready": c.readiness_status,
                            "exec": c.executed,
                            "risk": c.mutation_risk.value,
                        }
                        for c in model.controls
                    ],
                )

            # 6. Forms
            if model.forms:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (f:FormV5 {node_key: row.nk})
                    SET f.run_id = $run_id, f.form_id = row.fid, f.title = row.title,
                        f.route_pattern = row.rp, f.region = row.region, f.completed = row.comp
                    MERGE (r)-[:HAS_FORM]->(f)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, f.form_id),
                            "fid": f.form_id,
                            "title": f.title[:120],
                            "rp": f.route_pattern,
                            "region": f.region,
                            "comp": f.completed,
                        }
                        for f in model.forms
                    ],
                )

            # 7. Functionalities (+ edges to BehavioralSubStates)
            if model.functionalities:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (fn:FunctionalityV5 {node_key: row.nk})
                    SET fn.run_id = $run_id, fn.functionality_id = row.fid, fn.name = row.name,
                        fn.category = row.cat, fn.description = row.desc,
                        fn.status = row.status, fn.route_patterns = row.rps
                    MERGE (r)-[:HAS_FUNCTIONALITY]->(fn)
                    WITH fn, row
                    UNWIND row.sub_nks AS snk
                    OPTIONAL MATCH (s:BehavioralSubStateV5 {node_key: snk})
                    FOREACH (_ IN CASE WHEN s IS NOT NULL THEN [1] ELSE [] END |
                        MERGE (fn)-[:ON_SUBSTATE]->(s)
                    )
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, fn.functionality_id),
                            "fid": fn.functionality_id,
                            "name": fn.name[:120],
                            "cat": fn.category,
                            "desc": fn.description[:240],
                            "status": fn.status,
                            "rps": fn.route_patterns[:6],
                            "sub_nks": [_nk(run_id, sid) for sid in fn.substate_ids[:4]],
                        }
                        for fn in model.functionalities
                    ],
                )

            # 8. Workflows
            if model.workflows:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (w:WorkflowV5 {node_key: row.nk})
                    SET w.run_id = $run_id, w.workflow_id = row.wid, w.name = row.name,
                        w.status = row.status, w.step_count = row.sc, w.routes = row.routes
                    MERGE (r)-[:HAS_WORKFLOW]->(w)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, w.workflow_id),
                            "wid": w.workflow_id,
                            "name": w.name[:140],
                            "status": w.status,
                            "sc": len(w.step_transition_ids),
                            "routes": w.route_sequence[:8],
                        }
                        for w in model.workflows
                    ],
                )

            # 9. DomainEntities & EntityRelationships
            if model.entities:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (e:DomainEntityV5 {node_key: row.nk})
                    SET e.run_id = $run_id, e.entity_id = row.eid, e.name = row.name,
                        e.attributes_json = row.attrs, e.operations = row.ops, e.source = row.src
                    MERGE (r)-[:HAS_ENTITY]->(e)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, e.entity_id),
                            "eid": e.entity_id,
                            "name": e.name[:100],
                            "attrs": json.dumps(e.attributes),
                            "ops": e.operations[:8],
                            "src": e.evidence_source.value,
                        }
                        for e in model.entities
                    ],
                )
            if model.entity_relationships:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (e1:DomainEntityV5 {run_id: $run_id, name: row.src})
                    MATCH (e2:DomainEntityV5 {run_id: $run_id, name: row.dst})
                    MERGE (e1)-[rel:ENTITY_RELATIONSHIP {kind: row.kind, run_id: $run_id}]->(e2)
                    SET rel.knowledge_status = row.ks
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "src": er.source_entity,
                            "dst": er.target_entity,
                            "kind": er.relation_type,
                            "ks": er.knowledge_status,
                        }
                        for er in model.entity_relationships
                    ],
                )

            # 10. BusinessRules
            if model.business_rules:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (br:BusinessRuleV5 {node_key: row.nk})
                    SET br.run_id = $run_id, br.rule_id = row.rid, br.description = row.desc,
                        br.rule_kind = row.rk, br.scope = row.scope, br.route_pattern = row.rp, br.source = row.src
                    MERGE (r)-[:HAS_RULE]->(br)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, br.rule_id),
                            "rid": br.rule_id,
                            "desc": br.description[:240],
                            "rk": br.rule_kind,
                            "scope": br.scope,
                            "rp": br.route_pattern or "",
                            "src": br.evidence_source.value,
                        }
                        for br in model.business_rules
                    ],
                )

            # 11. ApiEndpoints
            if model.api_endpoints:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (ep:ApiEndpointV5 {node_key: row.nk})
                    SET ep.run_id = $run_id, ep.method = row.method, ep.endpoint_pattern = row.ep,
                        ep.status_code = row.sc, ep.is_mutating = row.mut
                    MERGE (r)-[:OBSERVED_API]->(ep)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, ep.exchange_id),
                            "method": ep.method,
                            "ep": ep.endpoint_pattern,
                            "sc": ep.status_code,
                            "mut": ep.is_mutating,
                        }
                        for ep in model.api_endpoints
                    ],
                )

            # 12. RiskIndicators
            if model.risk_indicators:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (rk:RiskIndicatorV5 {node_key: row.nk})
                    SET rk.run_id = $run_id, rk.risk_id = row.rid, rk.kind = row.kind,
                        rk.severity = row.sev, rk.description = row.desc, rk.route_pattern = row.rp
                    MERGE (r)-[:HAS_RISK]->(rk)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, rk.risk_id),
                            "rid": rk.risk_id,
                            "kind": rk.kind,
                            "sev": rk.severity,
                            "desc": rk.description[:240],
                            "rp": rk.route_pattern or "",
                        }
                        for rk in model.risk_indicators
                    ],
                )

            # 13. NonFunctionalObservations
            if model.non_functional_observations:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (nf:NFRObservationV5 {node_key: row.nk})
                    SET nf.run_id = $run_id, nf.obs_id = row.nid, nf.category = row.cat,
                        nf.metric_name = row.metric, nf.value = row.val,
                        nf.detail = row.detail, nf.route_pattern = row.rp
                    MERGE (r)-[:HAS_NFR]->(nf)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, nf.obs_id),
                            "nid": nf.obs_id,
                            "cat": nf.category,
                            "metric": nf.metric_name,
                            "val": nf.value,
                            "detail": nf.detail[:240],
                            "rp": nf.route_pattern or "",
                        }
                        for nf in model.non_functional_observations
                    ],
                )

            # 14. CoverageBoundaries
            if model.coverage_boundaries:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (r:ExplorationRunV5 {run_id: $run_id})
                    MERGE (b:CoverageBoundaryV5 {node_key: row.nk})
                    SET b.run_id = $run_id, b.boundary_id = row.bid, b.kind = row.kind,
                        b.route_pattern = row.rp, b.detail = row.detail
                    MERGE (r)-[:HAS_BOUNDARY]->(b)
                    """,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(run_id, b.boundary_id),
                            "bid": b.boundary_id,
                            "kind": b.kind,
                            "rp": b.route_pattern,
                            "detail": b.detail[:240],
                        }
                        for b in model.coverage_boundaries
                    ],
                )

            readback = _readback_phase1_counts(sess, run_id)
            counts_match = all(readback.get(k, -1) == v for k, v in expected.items())
            return {
                "saved": True,
                "run_id": run_id,
                "schema_version": SCHEMA_VERSION,
                "expected_counts": expected,
                "readback_counts": readback,
                "counts_match": counts_match,
            }
    except Exception as exc:
        return {"saved": False, "run_id": run_id, "schema_version": SCHEMA_VERSION, "reason": str(exc)[:180]}
    finally:
        driver.close()


def _readback_phase1_counts(sess: Any, run_id: str) -> dict[str, int]:
    queries = {
        "templates": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_TEMPLATE]->(n) RETURN count(n) AS c",
        "substates": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_TEMPLATE]->()-[:HAS_SUBSTATE]->(n) RETURN count(n) AS c",
        "controls": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_CONTROL]->(n) RETURN count(n) AS c",
        "forms": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_FORM]->(n) RETURN count(n) AS c",
        "functionalities": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_FUNCTIONALITY]->(n) RETURN count(n) AS c",
        "workflows": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_WORKFLOW]->(n) RETURN count(n) AS c",
        "entities": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_ENTITY]->(n) RETURN count(n) AS c",
        "business_rules": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_RULE]->(n) RETURN count(n) AS c",
        "api_endpoints": "MATCH (:ExplorationRunV5 {run_id: $r})-[:OBSERVED_API]->(n) RETURN count(n) AS c",
        "risk_indicators": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_RISK]->(n) RETURN count(n) AS c",
        "nfr_observations": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_NFR]->(n) RETURN count(n) AS c",
        "coverage_boundaries": "MATCH (:ExplorationRunV5 {run_id: $r})-[:HAS_BOUNDARY]->(n) RETURN count(n) AS c",
    }
    out: dict[str, int] = {}
    for k, q in queries.items():
        rec = sess.run(q, r=run_id).single()
        out[k] = int(rec["c"]) if rec else 0
    return out


def persist_phase2_plan_to_neo4j(plan: Any) -> dict[str, Any]:
    """Persist Phase 2 TestPlanV5, TestIntentV5 nodes, KB links, and Functionality links."""
    cfg = load_neo4j_settings()
    driver, err = _open_driver(cfg)
    if driver is None:
        return {"saved": False, "plan_id": getattr(plan, "plan_id", ""), "reason": err}

    run_id = plan.baseline_run_id
    plan_id = plan.plan_id
    try:
        with driver.session(database=cfg["database"]) as sess:
            _ensure_constraints(sess)
            sess.run(
                """
                MERGE (r:ExplorationRunV5 {run_id: $run_id})
                MERGE (p:TestPlanV5 {plan_id: $plan_id})
                SET p.baseline_run_id = $run_id, p.schema_version = $sv,
                    p.mode = $mode, p.strategy = $strategy,
                    p.feasible_count = $fc, p.rejected_count = $rc
                MERGE (r)-[:HAS_TEST_PLAN]->(p)
                """,
                run_id=run_id,
                plan_id=plan_id,
                sv=SCHEMA_VERSION,
                mode=plan.mode,
                strategy=plan.strategy,
                fc=len(plan.ranked_intents),
                rc=len(plan.rejected_intents),
            )

            if plan.ranked_intents:
                sess.run(
                    """
                    UNWIND $rows AS row
                    MATCH (p:TestPlanV5 {plan_id: $plan_id})
                    MERGE (ti:TestIntentV5 {node_key: row.nk})
                    SET ti.plan_id = $plan_id, ti.run_id = $run_id,
                        ti.intent_id = row.iid, ti.title = row.title,
                        ti.testing_category = row.cat, ti.generation_source = row.src,
                        ti.verification_mode = row.vmode, ti.priority_score = row.score,
                        ti.ranking_rationale = row.rat, ti.target_route = row.route,
                        ti.pre_execution_readiness = row.ready, ti.dual_rag_fusion = row.fusion
                    MERGE (p)-[:PLANNED_INTENT]->(ti)
                    WITH ti, row
                    OPTIONAL MATCH (fn:FunctionalityV5 {node_key: row.fn_nk})
                    FOREACH (_ IN CASE WHEN fn IS NOT NULL THEN [1] ELSE [] END |
                        MERGE (ti)-[:TARGETS_FUNCTIONALITY]->(fn)
                    )
                    WITH ti, row
                    UNWIND row.kbs AS kbid
                    MERGE (kb:KBEntryV5 {entry_id: kbid})
                    MERGE (ti)-[:USES_KB]->(kb)
                    """,
                    plan_id=plan_id,
                    run_id=run_id,
                    rows=[
                        {
                            "nk": _nk(plan_id, ti.intent_id),
                            "iid": ti.intent_id,
                            "title": ti.title[:180],
                            "cat": ti.testing_category.value,
                            "src": ti.generation_source,
                            "vmode": ti.verification_mode,
                            "score": float(ti.priority.total_score),
                            "rat": ti.ranking_rationale[:240],
                            "route": ti.target_route,
                            "ready": ti.pre_execution_readiness,
                            "fusion": ti.dual_rag_fusion_detail[:180],
                            "fn_nk": _nk(run_id, ti.functionality_id),
                            "kbs": list(ti.kb_references[:6]),
                        }
                        for ti in plan.ranked_intents
                    ],
                )
            rec = sess.run(
                "MATCH (:TestPlanV5 {plan_id: $pid})-[:PLANNED_INTENT]->(ti) RETURN count(ti) AS c",
                pid=plan_id,
            ).single()
            readback_intents = int(rec["c"]) if rec else 0
            return {
                "saved": True,
                "plan_id": plan_id,
                "expected_intents": len(plan.ranked_intents),
                "readback_intents": readback_intents,
                "counts_match": readback_intents == len(plan.ranked_intents),
            }
    except Exception as exc:
        return {"saved": False, "plan_id": plan_id, "reason": str(exc)[:180]}
    finally:
        driver.close()


def persist_phase3_record_to_neo4j(record: Any, target_url: str, runtime_discoveries: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Persist one Phase 3 ExecutionRecordV5, its OracleResults, RuntimeDiscoveries, and ValidatedDefect."""
    cfg = load_neo4j_settings()
    driver, err = _open_driver(cfg)
    if driver is None:
        return {"saved": False, "record_id": getattr(record, "record_id", ""), "reason": err}

    run_id = record.baseline_run_id
    plan_id = record.plan_id
    app_origin = origin_of(target_url) or target_url
    try:
        with driver.session(database=cfg["database"]) as sess:
            _ensure_constraints(sess)
            sess.run(
                """
                MERGE (app:ApplicationV5 {origin: $origin})
                MERGE (p:TestPlanV5 {plan_id: $plan_id})
                MERGE (ex:ExecutionRecordV5 {node_key: $ex_nk})
                SET ex.run_id = $run_id, ex.plan_id = $plan_id, ex.record_id = $rid,
                    ex.intent_id = $iid, ex.title = $title, ex.testing_category = $cat,
                    ex.verdict = $verdict, ex.failure_class = $fcls,
                    ex.oracle_reason = $oreason, ex.confirmed_2of2 = $cfm,
                    ex.fault_signature = $fsig, ex.total_ms = $ms,
                    ex.created_at = $created_at,
                    ex.oracle_results_json = $oracles_json
                MERGE (p)-[:HAS_EXECUTION]->(ex)
                WITH ex
                OPTIONAL MATCH (ti:TestIntentV5 {node_key: $ti_nk})
                FOREACH (_ IN CASE WHEN ti IS NOT NULL THEN [1] ELSE [] END |
                    MERGE (ti)-[:EXECUTED_AS]->(ex)
                )
                """,
                origin=app_origin,
                run_id=run_id,
                plan_id=plan_id,
                ex_nk=_nk(plan_id, record.record_id),
                ti_nk=_nk(plan_id, record.intent_id),
                rid=record.record_id,
                iid=record.intent_id,
                title=record.title[:180],
                cat=record.testing_category,
                verdict=record.verdict,
                fcls=record.failure_class,
                oreason=record.oracle_reason[:320],
                cfm=bool(record.confirmation.reproduced),
                fsig=record.confirmation.fault_signature[:160],
                ms=float(record.observation.budget.total_ms),
                created_at=record.created_at,
                oracles_json=json.dumps([o.model_dump() for o in record.oracle_results]),
            )

            # Persist ValidatedDefectV5 ONLY for genuinely confirmed 2/2 validated_defect!
            if record.verdict == "validated_defect" and record.confirmation.reproduced is True and record.confirmation.fault_signature:
                d_key = f"{app_origin}|{record.functionality_name}|{record.confirmation.fault_signature[:100]}"
                sess.run(
                    """
                    MERGE (app:ApplicationV5 {origin: $origin})
                    WITH app
                    MATCH (ex:ExecutionRecordV5 {node_key: $ex_nk})
                    MERGE (vd:ValidatedDefectV5 {defect_key: $dkey})
                    SET vd.origin = $origin, vd.latest_run_id = $run_id,
                        vd.functionality_id = $fid, vd.functionality_name = $fname,
                        vd.testing_category = $cat, vd.route = $route,
                        vd.fault_signature = $fsig, vd.title = $title,
                        vd.oracle_reason = $oreason, vd.attribution_summary = $attr,
                        vd.updated_at = $ts
                    MERGE (ex)-[:CONFIRMED_DEFECT]->(vd)
                    MERGE (app)-[:HAS_VALIDATED_DEFECT]->(vd)
                    """,
                    origin=app_origin,
                    ex_nk=_nk(plan_id, record.record_id),
                    dkey=d_key,
                    run_id=run_id,
                    fid=record.functionality_id,
                    fname=record.functionality_name,
                    cat=record.testing_category,
                    route=record.observation.target_route,
                    fsig=record.confirmation.fault_signature[:160],
                    title=record.title[:180],
                    oreason=record.oracle_reason[:300],
                    attr=record.confirmation.attribution_summary[:300],
                    ts=record.created_at,
                )

            # Persist RuntimeDiscoveryV5 nodes linked to execution & functionality
            for idx, disc in enumerate(runtime_discoveries or []):
                sess.run(
                    """
                    MATCH (ex:ExecutionRecordV5 {node_key: $ex_nk})
                    MERGE (rd:RuntimeDiscoveryV5 {node_key: $rd_nk})
                    SET rd.run_id = $run_id, rd.kind = $kind, rd.detail = $detail,
                        rd.spawned_intent_ids = $spawned
                    MERGE (ex)-[:DISCOVERED_RUNTIME]->(rd)
                    WITH rd
                    OPTIONAL MATCH (fn:FunctionalityV5 {node_key: $fn_nk})
                    FOREACH (_ IN CASE WHEN fn IS NOT NULL THEN [1] ELSE [] END |
                        MERGE (rd)-[:ENRICHED_FUNCTIONALITY]->(fn)
                    )
                    """,
                    ex_nk=_nk(plan_id, record.record_id),
                    rd_nk=_nk(record.record_id, f"disc_{idx}"),
                    run_id=run_id,
                    kind=str(disc.get("kind", "runtime_evidence")),
                    detail=str(disc.get("note", ""))[:240],
                    spawned=list(disc.get("new_intents", [])),
                    fn_nk=_nk(run_id, record.functionality_id),
                )

            return {"saved": True, "record_id": record.record_id, "verdict": record.verdict}
    except Exception as exc:
        return {"saved": False, "record_id": record.record_id, "reason": str(exc)[:180]}
    finally:
        driver.close()


def load_validated_defects_for_origin(
    target_url: str,
    exclude_run_id: str | None = None,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Retrieve cross-run confirmed ValidatedDefectV5 records for an application origin.

    Explicitly tags records as `historical_prior_run=True` and `reproduced_in_current_run=False`
    so callers never conflate prior-run memory with current-run defect reproduction.
    """
    cfg = load_neo4j_settings()
    driver, _ = _open_driver(cfg)
    if driver is None:
        return []
    app_origin = origin_of(target_url) or target_url
    try:
        with driver.session(database=cfg["database"]) as sess:
            rows = sess.run(
                """
                MATCH (:ApplicationV5 {origin: $origin})-[:HAS_VALIDATED_DEFECT]->(vd:ValidatedDefectV5)
                WHERE $excl IS NULL OR vd.latest_run_id <> $excl
                RETURN vd ORDER BY vd.updated_at DESC LIMIT $lim
                """,
                origin=app_origin,
                excl=exclude_run_id,
                lim=limit,
            )
            out: list[dict[str, Any]] = []
            for row in rows:
                vd = dict(row["vd"])
                out.append({
                    "defect_key": vd.get("defect_key", ""),
                    "origin": vd.get("origin", app_origin),
                    "prior_run_id": vd.get("latest_run_id", ""),
                    "functionality_name": vd.get("functionality_name", ""),
                    "testing_category": vd.get("testing_category", "functional"),
                    "route": vd.get("route", "/"),
                    "title": vd.get("title", ""),
                    "oracle_reason": vd.get("oracle_reason", ""),
                    "fault_signature": vd.get("fault_signature", ""),
                    "attribution_summary": vd.get("attribution_summary", ""),
                    "verdict": "validated_defect",
                    "reproduced_on_confirmation": True,
                    "historical_prior_run": True,
                    "reproduced_in_current_run": False,
                })
            return out
    except Exception:
        return []
    finally:
        driver.close()


def build_visualization_graph(
    model: ApplicationModelV5,
    plan: Any | None = None,
    loop_report: Any | None = None,
) -> dict[str, Any]:
    """Build a visualization-ready cross-phase graph ({nodes, edges, summary}) directly from JSON models."""
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    seen_nodes: set[str] = set()

    def _add_node(nid: str, label: str, kind: str, meta: dict[str, Any] | None = None) -> None:
        if nid in seen_nodes:
            return
        seen_nodes.add(nid)
        nodes.append({"id": nid, "label": label[:80], "kind": kind, **(meta or {})})

    _add_node(model.run_id, f"Run {model.run_id}", "ExplorationRunV5", {"url": model.target_url, "mode": model.mode})
    for t in model.templates:
        _add_node(t.template_id, t.route_pattern, "PageTemplateV5", {"heading": t.primary_heading})
        edges.append({"source": model.run_id, "target": t.template_id, "type": "HAS_TEMPLATE"})
    for s in model.substates:
        _add_node(s.substate_id, f"{s.route_pattern} ({s.active_overlay_kind or 'base'})", "BehavioralSubStateV5")
        edges.append({"source": s.template_id, "target": s.substate_id, "type": "HAS_SUBSTATE"})
    for tr in model.transitions:
        edges.append({"source": tr.from_substate_id, "target": tr.to_substate_id, "type": "CAUSAL_TRANSITION", "label": tr.control_label})
    for fn in model.functionalities:
        _add_node(fn.functionality_id, fn.name, "FunctionalityV5", {"category": fn.category})
        edges.append({"source": model.run_id, "target": fn.functionality_id, "type": "HAS_FUNCTIONALITY"})
        for sid in fn.substate_ids[:2]:
            edges.append({"source": fn.functionality_id, "target": sid, "type": "ON_SUBSTATE"})
    for e in model.entities:
        _add_node(e.entity_id, e.name, "DomainEntityV5")
        edges.append({"source": model.run_id, "target": e.entity_id, "type": "HAS_ENTITY"})

    if plan is not None:
        _add_node(plan.plan_id, f"Plan ({plan.strategy})", "TestPlanV5", {"mode": plan.mode})
        edges.append({"source": model.run_id, "target": plan.plan_id, "type": "HAS_TEST_PLAN"})
        for ti in plan.ranked_intents[:25]:
            _add_node(ti.intent_id, ti.title[:60], "TestIntentV5", {"score": ti.priority.total_score, "category": ti.testing_category.value})
            edges.append({"source": plan.plan_id, "target": ti.intent_id, "type": "PLANNED_INTENT"})
            edges.append({"source": ti.intent_id, "target": ti.functionality_id, "type": "TARGETS_FUNCTIONALITY"})

    if loop_report is not None:
        for rec in loop_report.records:
            _add_node(rec.record_id, f"[{rec.verdict}] {rec.title[:45]}", "ExecutionRecordV5", {"verdict": rec.verdict})
            edges.append({"source": rec.intent_id, "target": rec.record_id, "type": "EXECUTED_AS"})

    return {
        "schema_version": SCHEMA_VERSION,
        "summary": {"nodes": len(nodes), "edges": len(edges)},
        "nodes": nodes,
        "edges": edges,
    }
