import React, { useMemo, useState } from 'react'
import { Compass, Play, Search } from 'lucide-react'
import type { RunBundle } from '../types'

interface Phase1PageProps {
  selectedRun: RunBundle | null
  onContinuePhase2: (runId: string) => void
}

type P1Tab = 'functionalities' | 'pages_controls' | 'workflows_data' | 'audit'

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
        <div className="empty-state">
          Click <strong>+ New Run</strong> above to explore a web application and build its Phase 1 model.
        </div>
      </div>
    )
  }

  const cov = p1.coverage || {}
  const templates: any[] = p1.templates || []
  const substates: any[] = p1.substates || []
  const forms: any[] = p1.forms || []
  const workflows: any[] = p1.workflows || []
  const entities: any[] = p1.entities || []
  const rules: any[] = p1.business_rules || []
  const apis: any[] = p1.api_endpoints || []
  const risks: any[] = p1.risk_indicators || []
  const boundaries: any[] = p1.coverage_boundaries || []
  const audit16: any[] = p1.knowledge_audit_16 || []

  return (
    <section className="card">
      {/* Unified Header */}
      <div className="card-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <Compass size={15} />
          <h2 className="card-title">{p1.target_url}</h2>
          <span className="badge">{p1.architecture} · {p1.domain}</span>
          <span className={`badge ${p1.auth_scope === 'authenticated_verified' ? 'ok' : 'info'}`}>
            {p1.auth_scope}
          </span>
        </div>
        {!selectedRun.phase2 && (
          <button className="btn btn-primary btn-sm" onClick={() => onContinuePhase2(selectedRun.run_id)}>
            <Play size={13} /> Generate Phase 2 Plan
          </button>
        )}
      </div>

      {/* Plain-English Summary */}
      {p1.summary && (
        <div style={{ padding: '12px 18px', fontSize: 13.5, color: 'var(--text-secondary)' }}>
          {p1.summary}
        </div>
      )}

      {/* Quiet Inline Metric Strip (Zero Nested Boxes) */}
      <div className="metric-strip">
        <div className="metric-item">
          <span className="metric-label">Routes</span>
          <span className="metric-val">
            {cov.routes_visited ?? templates.length}/{cov.routes_discovered ?? templates.length}
          </span>
          <span className="metric-hint">{templates.length} templates · {substates.length} states</span>
        </div>
        <div className="metric-item">
          <span className="metric-label">Control Coverage</span>
          <span className="metric-val">{((cov.unique_control_coverage || 0) * 100).toFixed(1)}%</span>
          <span className="metric-hint">
            {cov.unique_controls_executed ?? 0}/{cov.unique_controls_authorized ?? 0} unique
          </span>
        </div>
        <div className="metric-item">
          <span className="metric-label">Actions</span>
          <span className="metric-val">
            {cov.actions_succeeded ?? 0}/{cov.actions_attempted ?? 0}
          </span>
          <span className="metric-hint">succeeded</span>
        </div>
        <div className="metric-item">
          <span className="metric-label">Functionalities</span>
          <span className="metric-val">{p1.functionalities?.length ?? 0}</span>
          <span className="metric-hint">{workflows.length} workflows</span>
        </div>
        <div className="metric-item">
          <span className="metric-label">Data & APIs</span>
          <span className="metric-val">{entities.length} entities</span>
          <span className="metric-hint">{apis.length} APIs · {rules.length} rules</span>
        </div>
      </div>

      {/* 4 Clean Single-Line Tabs + Search */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', borderBottom: '1px solid var(--border)', background: 'var(--surface-subtle)' }}>
        <div className="tab-bar" style={{ borderBottom: 'none', background: 'transparent' }}>
          {[
            ['functionalities', `Functionalities (${p1.functionalities?.length ?? 0})`],
            ['pages_controls', `Pages & Controls (${templates.length} / ${p1.controls?.length ?? 0})`],
            ['workflows_data', `Workflows & Data (${workflows.length + entities.length + apis.length})`],
            ['audit', `Coverage & Audit (${audit16.length})`],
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
        {(tab === 'functionalities' || tab === 'pages_controls') && (
          <div style={{ padding: '6px 14px', position: 'relative', width: 220 }}>
            <Search size={13} style={{ position: 'absolute', left: 23, top: 15, color: 'var(--text-muted)' }} />
            <input
              className="input"
              style={{ paddingLeft: 26, height: 30, fontSize: 12.5 }}
              placeholder="Filter…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
        )}
      </div>

      {/* Tab 1: Functionalities */}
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
              {funcs.length === 0 ? (
                <tr><td colSpan={5} className="empty-state">No matching functionalities.</td></tr>
              ) : (
                funcs.map((f: any) => (
                  <tr key={f.functionality_id}>
                    <td className="mono" style={{ fontWeight: 600 }}>{f.name}</td>
                    <td><span className="badge">{f.category}</span></td>
                    <td className="mono">{(f.route_patterns || []).join(', ')}</td>
                    <td>
                      <span className={`badge ${f.knowledge_status === 'observed' ? 'ok' : f.knowledge_status === 'inferred' ? 'info' : 'warn'}`}>
                        {f.knowledge_status}
                      </span>
                    </td>
                    <td style={{ color: 'var(--text-secondary)' }}>{f.description}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* Tab 2: Pages & Controls */}
      {tab === 'pages_controls' && (
        <div>
          <div className="sub-heading">Page Templates ({templates.length})</div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Route Pattern</th>
                  <th>Heading / Title</th>
                  <th>Auth State</th>
                  <th>Visits</th>
                </tr>
              </thead>
              <tbody>
                {templates.map((t: any) => (
                  <tr key={t.template_id}>
                    <td className="mono">{t.route_pattern}</td>
                    <td>{t.primary_heading || t.title}</td>
                    <td><span className="badge">{t.auth_state}</span></td>
                    <td>{t.visit_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="sub-heading">
            Interactive Controls ({controls.length} shown{forms.length > 0 ? ` · ${forms.length} forms` : ''})
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Label</th>
                  <th>Action / Role</th>
                  <th>Region</th>
                  <th>Readiness</th>
                  <th>Executed</th>
                </tr>
              </thead>
              <tbody>
                {controls.slice(0, 60).map((c: any) => (
                  <tr key={c.control_id}>
                    <td>{c.label || c.control_id}</td>
                    <td className="mono">{c.action_type} · {c.role}</td>
                    <td>{c.region}</td>
                    <td>
                      <span className={`badge ${c.readiness_status === 'actionable' ? 'ok' : 'warn'}`}>
                        {c.readiness_status}
                      </span>
                    </td>
                    <td>{c.executed ? <span className="badge ok">Yes</span> : 'No'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 3: Workflows, Entities, Rules & APIs */}
      {tab === 'workflows_data' && (
        <div>
          <div className="sub-heading">Workflows ({workflows.length})</div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Workflow</th>
                  <th>Status</th>
                  <th>Steps</th>
                  <th>Routes</th>
                </tr>
              </thead>
              <tbody>
                {workflows.length === 0 ? (
                  <tr><td colSpan={4} className="empty-state">No multi-step workflows discovered.</td></tr>
                ) : (
                  workflows.map((w: any) => (
                    <tr key={w.workflow_id}>
                      <td style={{ fontWeight: 500 }}>{w.name}</td>
                      <td>
                        <span className={`badge ${w.status === 'completed' ? 'ok' : 'warn'}`}>{w.status}</span>
                      </td>
                      <td>{(w.step_transition_ids || []).length}</td>
                      <td className="mono">{(w.route_patterns || []).join(' → ')}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <div className="sub-heading">Domain Entities ({entities.length}) · Business Rules ({rules.length}) · APIs ({apis.length})</div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Type</th>
                  <th>Name / Endpoint</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {entities.map((e: any) => (
                  <tr key={e.entity_id}>
                    <td><span className="badge info">Entity</span></td>
                    <td className="mono">{e.name}</td>
                    <td className="mono">{(e.fields || []).map((f: any) => f.name).join(', ') || '—'}</td>
                  </tr>
                ))}
                {rules.map((r: any) => (
                  <tr key={r.rule_id}>
                    <td><span className="badge warn">Rule</span></td>
                    <td className="mono">{r.rule_kind}</td>
                    <td>{r.description}</td>
                  </tr>
                ))}
                {apis.map((a: any) => (
                  <tr key={a.endpoint_id}>
                    <td><span className="badge ok">API</span></td>
                    <td className="mono">{a.method} {a.url_pattern}</td>
                    <td className="mono">Status {(a.observed_statuses || []).join(', ')} ({a.call_count} calls)</td>
                  </tr>
                ))}
                {entities.length === 0 && rules.length === 0 && apis.length === 0 && (
                  <tr><td colSpan={3} className="empty-state">No entities, business rules, or API endpoints observed.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 4: 16-Category Audit & Boundaries */}
      {tab === 'audit' && (
        <div>
          <div className="sub-heading">16-Category Application Knowledge Audit</div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Category</th>
                  <th>Status</th>
                  <th>Count</th>
                  <th>Summary</th>
                </tr>
              </thead>
              <tbody>
                {audit16.map((a: any) => (
                  <tr key={a.category}>
                    <td className="mono">{a.category}</td>
                    <td>
                      <span className={`badge ${a.status === 'observed' ? 'ok' : a.status === 'inferred' ? 'info' : 'warn'}`}>
                        {a.status}
                      </span>
                    </td>
                    <td className="mono">{a.item_count}</td>
                    <td style={{ color: 'var(--text-secondary)' }}>{a.summary}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {(risks.length > 0 || boundaries.length > 0) && (
            <>
              <div className="sub-heading">Risks ({risks.length}) & Coverage Boundaries ({boundaries.length})</div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Kind</th>
                      <th>Route</th>
                      <th>Detail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {risks.map((r: any, i: number) => (
                      <tr key={`r_${i}`}>
                        <td><span className="badge err">{r.kind}</span></td>
                        <td className="mono">{r.route_pattern || '—'}</td>
                        <td>{r.detail}</td>
                      </tr>
                    ))}
                    {boundaries.slice(0, 20).map((b: any, i: number) => (
                      <tr key={`b_${i}`}>
                        <td><span className="badge warn">{b.kind}</span></td>
                        <td className="mono">{b.route_pattern || '—'}</td>
                        <td>{b.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}
    </section>
  )
}
