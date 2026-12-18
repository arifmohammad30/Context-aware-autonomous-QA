import React, { useMemo, useState } from 'react'
import { Compass, Play, Search } from 'lucide-react'
import type { RunBundle } from '../types'

interface Phase1PageProps {
  selectedRun: RunBundle | null
  onContinuePhase2: (runId: string) => void
}

type P1Tab = 'functionalities' | 'structure' | 'controls' | 'workflows' | 'entities' | 'apis_risks' | 'audit16'

export function Phase1Page({ selectedRun, onContinuePhase2 }: Phase1PageProps) {
  const [tab, setTab] = useState<P1Tab>('functionalities')
  const [query, setQuery] = useState('')

  const p1 = selectedRun?.phase1
  const q = query.trim().toLowerCase()

  const funcs: any[] = useMemo(() => {
    const list = p1?.functionalities || []
    if (!q) return list
    return list.filter((f: any) =>
      `${f.name} ${f.category} ${f.description} ${(f.route_patterns || []).join(' ')}`.toLowerCase().includes(q),
    )
  }, [p1, q])

  const controls: any[] = useMemo(() => {
    const list = p1?.controls || []
    if (!q) return list
    return list.filter((c: any) =>
      `${c.label} ${c.role} ${c.region} ${c.readiness_status} ${c.action_type}`.toLowerCase().includes(q),
    )
  }, [p1, q])

  if (!selectedRun || !p1) {
    return (
      <div className="card">
        <div className="empty-state">Select or run a Phase 1 exploration to inspect the 16-category application model.</div>
      </div>
    )
  }

  const cov = p1.coverage || {}
  const templates: any[] = p1.templates || []
  const substates: any[] = p1.substates || []
  const forms: any[] = p1.forms || []
  const workflows: any[] = p1.workflows || []
  const transitions: any[] = p1.transitions || []
  const entities: any[] = p1.entities || []
  const rels: any[] = p1.entity_relationships || []
  const rules: any[] = p1.business_rules || []
  const apis: any[] = p1.api_endpoints || []
  const risks: any[] = p1.risk_indicators || []
  const nfrs: any[] = p1.non_functional_observations || []
  const boundaries: any[] = p1.coverage_boundaries || []
  const audit16: any[] = p1.knowledge_audit_16 || []

  return (
    <>
      <div className="card">
        <div className="card-header">
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <Compass size={15} />
            <h2 className="card-title">Phase 1 Model: {p1.target_url}</h2>
            <span className="badge">{p1.architecture}</span>
            <span className="badge">{p1.domain}</span>
            <span className={`badge ${p1.auth_scope === 'authenticated_verified' ? 'ok' : 'info'}`}>
              auth: {p1.auth_scope}
            </span>
          </div>
          {!selectedRun.phase2 && (
            <button className="btn btn-primary btn-sm" onClick={() => onContinuePhase2(selectedRun.run_id)}>
              <Play size={13} /> Generate Phase 2 Plan
            </button>
          )}
        </div>
        <div className="card-body">
          <div style={{ marginBottom: 12, color: 'var(--text-secondary)' }}>{p1.summary}</div>
          <div className="kpi-grid">
            <div className="kpi-card">
              <div className="kpi-label">Routes Visited</div>
              <div className="kpi-value">
                {cov.routes_visited ?? 0}/{cov.routes_discovered ?? 0}
              </div>
              <div className="kpi-sub">
                {templates.length} templates · {substates.length} substates
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Unique Control Cov</div>
              <div className="kpi-value">{((cov.unique_control_coverage || 0) * 100).toFixed(1)}%</div>
              <div className="kpi-sub">
                {cov.unique_controls_executed ?? 0}/{cov.unique_controls_authorized ?? 0} unique controls
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">State-Action Cov</div>
              <div className="kpi-value">{((cov.state_action_coverage || 0) * 100).toFixed(1)}%</div>
              <div className="kpi-sub">
                {cov.actions_succeeded ?? 0}/{cov.actions_attempted ?? 0} actions succeeded
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Domain Knowledge</div>
              <div className="kpi-value">{p1.functionalities?.length ?? 0} funcs</div>
              <div className="kpi-sub">
                {entities.length} entities · {rules.length} rules · {apis.length} APIs
              </div>
            </div>
            <div className="kpi-card">
              <div className="kpi-label">Workflows & Risks</div>
              <div className="kpi-value">{workflows.length} wfs</div>
              <div className="kpi-sub">
                {risks.length} risks · {boundaries.length} boundaries
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap' }}>
          <div className="tab-bar" style={{ borderBottom: 'none' }}>
            {[
              ['functionalities', `Functionalities (${p1.functionalities?.length ?? 0})`],
              ['structure', `Templates & States (${templates.length}/${substates.length})`],
              ['controls', `Controls & Forms (${p1.controls?.length ?? 0}/${forms.length})`],
              ['workflows', `Workflows & Transitions (${workflows.length}/${transitions.length})`],
              ['entities', `Entities & Rules (${entities.length}/${rules.length})`],
              ['apis_risks', `APIs, Risks & Boundaries (${apis.length}/${risks.length}/${boundaries.length})`],
              ['audit16', `16-Category Audit (${audit16.length})`],
            ].map(([id, label]) => (
              <button
                key={id}
                className={`tab-btn ${tab === id ? 'active' : ''}`}
                onClick={() => setTab(id as P1Tab)}
              >
                {label}
              </button>
            ))}
          </div>
          <div style={{ padding: '6px 14px', position: 'relative', width: 250 }}>
            <Search size={13} style={{ position: 'absolute', left: 23, top: 16, color: 'var(--text-muted)' }} />
            <input
              className="input"
              style={{ paddingLeft: 26, height: 30 }}
              placeholder="Filter items..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
        </div>
        <div style={{ borderTop: '1px solid var(--border)' }}>
          {tab === 'functionalities' && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Functionality</th>
                    <th>Category</th>
                    <th>Routes</th>
                    <th>Status</th>
                    <th>Description</th>
                  </tr>
                </thead>
                <tbody>
                  {funcs.map((f: any) => (
                    <tr key={f.functionality_id}>
                      <td className="mono">{f.name}</td>
                      <td><span className="badge">{f.category}</span></td>
                      <td className="mono">{(f.route_patterns || []).join(', ')}</td>
                      <td>
                        <span className={`badge ${f.knowledge_status === 'observed' ? 'ok' : f.knowledge_status === 'inferred' ? 'info' : 'warn'}`}>
                          {f.status} / {f.knowledge_status}
                        </span>
                      </td>
                      <td>{f.description}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === 'structure' && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Template ID</th>
                    <th>Route Pattern</th>
                    <th>Primary Heading</th>
                    <th>Auth</th>
                    <th>Visits</th>
                  </tr>
                </thead>
                <tbody>
                  {templates.map((t: any) => (
                    <tr key={t.template_id}>
                      <td className="mono">{t.template_id}</td>
                      <td className="mono">{t.route_pattern}</td>
                      <td>{t.primary_heading || t.title}</td>
                      <td><span className="badge">{t.auth_state}</span></td>
                      <td>{t.visit_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {(p1.unvisited_routes || []).length > 0 && (
                <div style={{ padding: 14, borderTop: '1px solid var(--border)', fontSize: 12.5 }}>
                  <strong>Unvisited Discovered Routes ({p1.unvisited_routes.length}):</strong>{' '}
                  <span className="mono">{p1.unvisited_routes.slice(0, 12).join(', ')}</span>
                </div>
              )}
            </div>
          )}

          {tab === 'controls' && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Label</th>
                    <th>Action / Role</th>
                    <th>Region</th>
                    <th>Readiness</th>
                    <th>Risk</th>
                    <th>Executed</th>
                  </tr>
                </thead>
                <tbody>
                  {controls.slice(0, 120).map((c: any) => (
                    <tr key={c.control_id}>
                      <td>{c.label}</td>
                      <td className="mono">{c.action_type} · {c.role}</td>
                      <td><span className="badge">{c.region}</span></td>
                      <td>
                        <span className={`badge ${c.readiness_status === 'actionable' ? 'ok' : c.readiness_status === 'disabled' ? 'warn' : 'err'}`}>
                          {c.readiness_status}
                        </span>
                      </td>
                      <td><span className="badge">{c.mutation_risk}</span></td>
                      <td>{c.executed ? 'Yes' : 'No'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === 'workflows' && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Workflow</th>
                    <th>Status</th>
                    <th>Route Sequence</th>
                    <th>Steps</th>
                  </tr>
                </thead>
                <tbody>
                  {workflows.map((w: any) => (
                    <tr key={w.workflow_id}>
                      <td className="mono">{w.name}</td>
                      <td>
                        <span className={`badge ${w.status === 'completed' ? 'ok' : w.status === 'partial' ? 'warn' : 'info'}`}>
                          {w.status}
                        </span>
                      </td>
                      <td className="mono">{(w.route_sequence || []).join(' → ')}</td>
                      <td>{(w.step_summaries || []).slice(0, 4).join(' | ')}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === 'entities' && (
            <div className="card-body" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Domain Entity</th>
                      <th>Attributes</th>
                      <th>Operations</th>
                      <th>Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {entities.length === 0 ? (
                      <tr><td colSpan={4} className="empty-state">No domain entities observed on this application.</td></tr>
                    ) : (
                      entities.map((e: any) => (
                        <tr key={e.entity_id}>
                          <td className="mono"><strong>{e.name}</strong></td>
                          <td className="mono">{Object.keys(e.attributes || {}).slice(0, 8).join(', ') || '—'}</td>
                          <td>{(e.operations || []).join(', ') || '—'}</td>
                          <td><span className="badge">{e.evidence_source}</span></td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
              {rels.length > 0 && (
                <div>
                  <strong>Entity Relationships ({rels.length}):</strong>{' '}
                  {rels.map((r: any) => `${r.source_entity} —[${r.relation_type}]→ ${r.target_entity}`).join(' · ')}
                </div>
              )}
              {rules.length > 0 && (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Business Rule</th>
                        <th>Kind / Scope</th>
                        <th>Route</th>
                      </tr>
                    </thead>
                    <tbody>
                      {rules.map((br: any) => (
                        <tr key={br.rule_id}>
                          <td>{br.description}</td>
                          <td><span className="badge">{br.rule_kind} · {br.scope}</span></td>
                          <td className="mono">{br.route_pattern}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}

          {tab === 'apis_risks' && (
            <div className="card-body" style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
              <div>
                <strong>Observed API Endpoints ({apis.length})</strong>
                <div className="table-wrap" style={{ marginTop: 6 }}>
                  <table>
                    <thead>
                      <tr><th>Method</th><th>Endpoint Pattern</th><th>Status</th><th>Mutating</th></tr>
                    </thead>
                    <tbody>
                      {apis.length === 0 ? (
                        <tr><td colSpan={4} style={{ color: 'var(--text-muted)' }}>No XHR/Fetch API calls observed (client-side or SSR app).</td></tr>
                      ) : (
                        apis.map((ep: any) => (
                          <tr key={ep.exchange_id}>
                            <td className="mono">{ep.method}</td>
                            <td className="mono">{ep.endpoint_pattern}</td>
                            <td><span className={`badge ${ep.status_code >= 500 ? 'err' : ep.status_code >= 400 ? 'warn' : 'ok'}`}>{ep.status_code}</span></td>
                            <td>{ep.is_mutating ? 'Yes' : 'No'}</td>
                          </tr>
                        ))
                      )}
                    </tbody>
                  </table>
                </div>
              </div>

              <div>
                <strong>Risk Indicators ({risks.length}) & NFR Observations ({nfrs.length})</strong>
                <div className="table-wrap" style={{ marginTop: 6 }}>
                  <table>
                    <thead>
                      <tr><th>Kind</th><th>Severity</th><th>Route</th><th>Description</th></tr>
                    </thead>
                    <tbody>
                      {risks.map((rk: any) => (
                        <tr key={rk.risk_id}>
                          <td className="mono">{rk.kind}</td>
                          <td><span className={`badge ${rk.severity === 'high' ? 'err' : rk.severity === 'medium' ? 'warn' : 'info'}`}>{rk.severity}</span></td>
                          <td className="mono">{rk.route_pattern}</td>
                          <td>{rk.description}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              {boundaries.length > 0 && (
                <div>
                  <strong>Coverage Boundaries ({boundaries.length})</strong>
                  <div style={{ marginTop: 6, display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                    {boundaries.slice(0, 16).map((b: any) => (
                      <span key={b.boundary_id} className="badge warn" title={b.detail}>
                        {b.kind} ({b.route_pattern})
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}

          {tab === 'audit16' && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Modeling Category</th>
                    <th>Status</th>
                    <th>Count</th>
                    <th>Summary</th>
                  </tr>
                </thead>
                <tbody>
                  {audit16.map((a: any, i: number) => (
                    <tr key={i}>
                      <td><strong>{a.category}</strong></td>
                      <td>
                        <span className={`badge ${a.status === 'observed' ? 'ok' : a.status === 'inferred' ? 'info' : 'warn'}`}>
                          {a.status}
                        </span>
                      </td>
                      <td>{a.item_count}</td>
                      <td>{a.summary}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </>
  )
}
