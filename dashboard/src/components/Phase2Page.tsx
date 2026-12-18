import React, { useMemo, useState } from 'react'
import { Play, Search, Sparkles } from 'lucide-react'
import type { RunBundle } from '../types'

interface Phase2PageProps {
  selectedRun: RunBundle | null
  onContinuePhase2: (runId: string) => void
  onRunSingleIntent: (runId: string, intentId: string) => void
}

type P2Tab = 'intents' | 'matrix' | 'rejected'

export function Phase2Page({ selectedRun, onContinuePhase2, onRunSingleIntent }: Phase2PageProps) {
  const [tab, setTab] = useState<P2Tab>('intents')
  const [query, setQuery] = useState('')
  const [sourceFilter, setSourceFilter] = useState<string>('all')
  const [selectedIntentId, setSelectedIntentId] = useState<string | null>(null)

  const p2 = selectedRun?.phase2
  const intents: any[] = p2?.ranked_intents || []
  const rejected: any[] = p2?.rejected_intents || []
  const cm = p2?.coverage_matrix || {}

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return intents.filter((ti) => {
      if (sourceFilter !== 'all' && ti.generation_source !== sourceFilter) return false
      if (!q) return true
      return `${ti.title} ${ti.testing_category} ${ti.functionality_name} ${ti.target_route} ${ti.technique}`
        .toLowerCase()
        .includes(q)
    })
  }, [intents, query, sourceFilter])

  const selectedIntent = useMemo(
    () => filtered.find((i) => i.intent_id === selectedIntentId) || filtered[0] || null,
    [filtered, selectedIntentId],
  )

  if (!selectedRun) {
    return <div className="card"><div className="empty-state">Select a run to inspect Phase 2 test intelligence.</div></div>
  }

  if (!p2) {
    return (
      <div className="card">
        <div className="empty-state">
          <p>No Phase 2 test plan has been generated for <span className="mono">{selectedRun.run_id}</span> yet.</p>
          <button className="btn btn-primary" onClick={() => onContinuePhase2(selectedRun.run_id)}>
            <Play size={14} /> Generate Phase 2 Plan Now
          </button>
        </div>
      </div>
    )
  }

  const assertiveCount = intents.filter((i) => i.verification_mode === 'assertive').length
  const fusedCount = intents.filter((i) => Boolean((i.dual_rag_fusion_detail || '').trim())).length
  const llmCount = intents.filter((i) => i.generation_source === 'llm_assisted').length

  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Feasible Intents</div>
          <div className="kpi-value">{intents.length}</div>
          <div className="kpi-sub">Strategy: {p2.strategy} · Mode: {p2.mode}</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Assertive Oracles</div>
          <div className="kpi-value">{assertiveCount}</div>
          <div className="kpi-sub">
            {intents.length ? `${((assertiveCount / intents.length) * 100).toFixed(1)}%` : '0%'} assertive
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Dual-RAG Fused</div>
          <div className="kpi-value">{fusedCount}</div>
          <div className="kpi-sub">Joint Testing KB + Defect KB</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Hybrid LLM Scenarios</div>
          <div className="kpi-value">{llmCount}</div>
          <div className="kpi-sub">{rejected.length} rejected at validation</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Applicable Cells</div>
          <div className="kpi-value">{cm.total_applicable_cells ?? 0}</div>
          <div className="kpi-sub">{cm.total_functionalities ?? 0} functionalities</div>
        </div>
      </div>

      <div className="card">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap' }}>
          <div className="tab-bar" style={{ borderBottom: 'none' }}>
            <button className={`tab-btn ${tab === 'intents' ? 'active' : ''}`} onClick={() => setTab('intents')}>
              Ranked Test Intents ({intents.length})
            </button>
            <button className={`tab-btn ${tab === 'matrix' ? 'active' : ''}`} onClick={() => setTab('matrix')}>
              22-Category Coverage Matrix
            </button>
            <button className={`tab-btn ${tab === 'rejected' ? 'active' : ''}`} onClick={() => setTab('rejected')}>
              Rejected Candidates ({rejected.length})
            </button>
          </div>
          {tab === 'intents' && (
            <div style={{ display: 'flex', gap: 8, padding: '6px 14px' }}>
              <div style={{ position: 'relative', width: 210 }}>
                <Search size={13} style={{ position: 'absolute', left: 9, top: 9, color: 'var(--text-muted)' }} />
                <input
                  className="input"
                  style={{ paddingLeft: 26, height: 30 }}
                  placeholder="Filter intents..."
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
              </div>
              <select
                className="select"
                style={{ width: 155, height: 30 }}
                value={sourceFilter}
                onChange={(e) => setSourceFilter(e.target.value)}
              >
                <option value="all">All Sources</option>
                <option value="deterministic">Deterministic</option>
                <option value="knowledge_driven">Dual-RAG</option>
                <option value="llm_assisted">Hybrid LLM</option>
              </select>
            </div>
          )}
        </div>

        <div className="card-body" style={{ borderTop: '1px solid var(--border)' }}>
          {tab === 'intents' && (
            <div className="split-pane">
              <div className="table-wrap" style={{ maxHeight: 620, overflowY: 'auto' }}>
                <table>
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Score</th>
                      <th>Test Intent</th>
                      <th>Category / Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filtered.map((ti, idx) => (
                      <tr
                        key={ti.intent_id}
                        style={{
                          cursor: 'pointer',
                          background: selectedIntent?.intent_id === ti.intent_id ? 'var(--accent-soft)' : undefined,
                        }}
                        onClick={() => setSelectedIntentId(ti.intent_id)}
                      >
                        <td className="mono">{idx + 1}</td>
                        <td className="mono"><strong>{Number(ti.priority?.total_score || 0).toFixed(3)}</strong></td>
                        <td>
                          <div style={{ fontWeight: 500 }}>{ti.title}</div>
                          <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                            {ti.functionality_name} · {ti.target_route}
                          </div>
                        </td>
                        <td>
                          <span className="badge">{ti.testing_category}</span>{' '}
                          <span className={`badge ${ti.generation_source === 'knowledge_driven' ? 'info' : ti.generation_source === 'llm_assisted' ? 'ok' : ''}`}>
                            {ti.generation_source}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {selectedIntent ? (
                <div className="card" style={{ boxShadow: 'none' }}>
                  <div className="card-header">
                    <h3 className="card-title"><Sparkles size={14} /> Intent Details</h3>
                    <button
                      className="btn btn-primary btn-sm"
                      onClick={() => onRunSingleIntent(selectedRun.run_id, selectedIntent.intent_id)}
                    >
                      <Play size={12} /> Run Intent
                    </button>
                  </div>
                  <div className="card-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
                    <div>
                      <div style={{ fontWeight: 600, fontSize: 14 }}>{selectedIntent.title}</div>
                      <div style={{ marginTop: 6, display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                        <span className="badge info">{selectedIntent.testing_category}</span>
                        <span className={`badge ${selectedIntent.verification_mode === 'assertive' ? 'ok' : 'warn'}`}>
                          {selectedIntent.verification_mode}
                        </span>
                        <span className="badge">{selectedIntent.pre_execution_readiness}</span>
                        {selectedIntent.dual_rag_fusion_detail && <span className="badge ok">Dual-RAG Fused</span>}
                      </div>
                    </div>

                    {selectedIntent.dual_rag_fusion_detail && (
                      <div style={{ fontSize: 12, background: 'var(--ok-bg)', border: '1px solid var(--ok-border)', padding: '8px 10px', borderRadius: 6 }}>
                        <strong>Dual-RAG Fusion:</strong> {selectedIntent.dual_rag_fusion_detail}
                      </div>
                    )}

                    <div>
                      <strong style={{ fontSize: 12 }}>Priority Breakdown (Total: {Number(selectedIntent.priority?.total_score || 0).toFixed(3)})</strong>
                      <div style={{ display: 'flex', flexDirection: 'column', gap: 5, marginTop: 6 }}>
                        {[
                          ['Risk', selectedIntent.priority?.risk],
                          ['Functional Importance', selectedIntent.priority?.functional_importance],
                          ['KB Relevance', selectedIntent.priority?.kb_relevance],
                          ['Historical Defect Rel.', selectedIntent.priority?.historical_defect_relevance],
                          ['Coverage Gap', selectedIntent.priority?.coverage_gap],
                          ['Oracle Confidence', selectedIntent.priority?.oracle_confidence],
                          ['State Proximity', selectedIntent.priority?.state_proximity],
                          ['Execution Cost (-)', selectedIntent.priority?.execution_cost_penalty, 'warn'],
                        ].map(([lbl, val, cls]) => (
                          <div key={String(lbl)} className="bar-row">
                            <span style={{ color: 'var(--text-secondary)' }}>{lbl}</span>
                            <div className="bar-track">
                              <div
                                className={`bar-fill ${cls || ''}`}
                                style={{ width: `${Math.min(100, Math.max(0, Number(val || 0) * 100))}%` }}
                              />
                            </div>
                            <span className="mono">{Number(val || 0).toFixed(2)}</span>
                          </div>
                        ))}
                      </div>
                    </div>

                    <div>
                      <strong style={{ fontSize: 12 }}>Execution Steps ({(selectedIntent.steps || []).length})</strong>
                      <div style={{ marginTop: 6, display: 'flex', flexDirection: 'column', gap: 4 }}>
                        {(selectedIntent.steps || []).map((s: any) => (
                          <div key={s.step_index} className="mono" style={{ fontSize: 11.5, padding: '4px 8px', background: 'var(--surface-subtle)', borderRadius: 4 }}>
                            {s.step_index}. <strong>{s.action}</strong> {s.control_label || s.target_route || ''}{' '}
                            {s.input_value !== null && s.input_value !== undefined ? `= "${s.input_value}"` : ''}{' '}
                            {s.locators?.length ? `[${s.locators.length} locators: ${s.locators[0].strategy}]` : ''}
                          </div>
                        ))}
                      </div>
                    </div>

                    <div>
                      <strong style={{ fontSize: 12 }}>7-Level Oracles ({(selectedIntent.oracles || []).length})</strong>
                      <div style={{ marginTop: 6, display: 'flex', flexDirection: 'column', gap: 6 }}>
                        {(selectedIntent.oracles || []).map((o: any, i: number) => (
                          <div key={i} style={{ fontSize: 12, padding: '6px 8px', border: '1px solid var(--border)', borderRadius: 6 }}>
                            <span className="badge info">{o.oracle_level}</span>{' '}
                            <span className="mono">{o.check_kind}</span>
                            <div style={{ marginTop: 3, color: 'var(--text-secondary)' }}>{o.description}</div>
                          </div>
                        ))}
                      </div>
                    </div>

                    {(selectedIntent.kb_references || []).length > 0 && (
                      <div style={{ fontSize: 12 }}>
                        <strong>KB References:</strong>{' '}
                        {selectedIntent.kb_references.map((k: string) => (
                          <span key={k} className="badge mono" style={{ marginRight: 4 }}>{k}</span>
                        ))}
                      </div>
                    )}
                  </div>
                </div>
              ) : null}
            </div>
          )}

          {tab === 'matrix' && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Functionality</th>
                    <th>Applicable Categories & Coverage</th>
                  </tr>
                </thead>
                <tbody>
                  {(cm.functionalities || []).map((fn: any) => (
                    <tr key={fn.functionality_id}>
                      <td className="mono"><strong>{fn.functionality_name}</strong></td>
                      <td>
                        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                          {(fn.categories || []).map((c: any) => (
                            <span
                              key={c.category}
                              className={`badge ${
                                c.confirmed_defects > 0
                                  ? 'err'
                                  : c.verified_behavioral_covered > 0
                                    ? 'ok'
                                    : c.generated > 0
                                      ? 'info'
                                      : ''
                              }`}
                              title={`generated=${c.generated}, attempts=${c.attempts}, verified=${c.verified_behavioral_covered}`}
                            >
                              {c.category}: {c.verified_behavioral_covered}/{c.generated}
                            </span>
                          ))}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === 'rejected' && (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Title</th>
                    <th>Category</th>
                    <th>Feasibility / Rejection Reason</th>
                  </tr>
                </thead>
                <tbody>
                  {rejected.length === 0 ? (
                    <tr><td colSpan={3} className="empty-state">Zero intents rejected at validation for this plan.</td></tr>
                  ) : (
                    rejected.map((r: any) => (
                      <tr key={r.intent_id}>
                        <td>{r.title}</td>
                        <td><span className="badge">{r.testing_category}</span></td>
                        <td>{r.feasibility_reason} · {r.oracle_suitability_reason}</td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </>
  )
}
