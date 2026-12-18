import React, { useState } from 'react'
import { CheckCircle2, Play, PlayCircle, ShieldAlert } from 'lucide-react'
import type { RunBundle } from '../types'

interface Phase3PageProps {
  selectedRun: RunBundle | null
  onContinuePhase3: (runId: string) => void
}

function verdictBadgeClass(verdict: string): string {
  if (verdict === 'passed') return 'ok'
  if (verdict === 'validated_defect') return 'err'
  if (verdict === 'potential_defect' || verdict === 'inconclusive') return 'warn'
  return ''
}

export function Phase3Page({ selectedRun, onContinuePhase3 }: Phase3PageProps) {
  const [selectedRecordIdx, setSelectedRecordIdx] = useState(0)
  const p3 = selectedRun?.phase3

  if (!selectedRun) {
    return <div className="card"><div className="empty-state">Select a run to inspect Phase 3 execution and validation.</div></div>
  }

  if (!p3) {
    return (
      <div className="card">
        <div className="empty-state">
          <p>Phase 3 closed-loop execution has not been run for <span className="mono">{selectedRun.run_id}</span> yet.</p>
          <button className="btn btn-primary" onClick={() => onContinuePhase3(selectedRun.run_id)}>
            <Play size={14} /> Run Phase 3 Closed Loop Now
          </button>
        </div>
      </div>
    )
  }

  const records: any[] = p3.records || []
  const traces: any[] = p3.iteration_traces || []
  const verdicts: Record<string, number> = p3.verdict_counts || {}
  const budget = p3.total_budget || {}
  const activeRec = records[selectedRecordIdx] || records[0] || null
  const activeTrace = traces[selectedRecordIdx] || null

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
      <div className="card">
        <div className="metric-strip" style={{ borderTop: 'none', borderBottom: 'none' }}>
          <div className="metric-item">
            <span className="metric-label">Executed</span>
            <span className="metric-val">{p3.iterations_completed ?? records.length}</span>
            <span className="metric-hint">{p3.termination_reason}</span>
          </div>
          <div className="metric-item">
            <span className="metric-label">Passed</span>
            <span className="metric-val" style={{ color: 'var(--ok)' }}>{verdicts.passed || 0}</span>
            <span className="metric-hint">verified / healthy</span>
          </div>
          <div className="metric-item">
            <span className="metric-label">Confirmed Defects (2/2)</span>
            <span className="metric-val" style={{ color: 'var(--err)' }}>{verdicts.validated_defect || 0}</span>
            <span className="metric-hint">{verdicts.potential_defect || 0} potential (1/2)</span>
          </div>
          <div className="metric-item">
            <span className="metric-label">Inconclusive / Failed</span>
            <span className="metric-val">{(verdicts.inconclusive || 0) + (verdicts.execution_failed || 0)}</span>
            <span className="metric-hint">{verdicts.inconclusive || 0} inconcl · {verdicts.execution_failed || 0} err</span>
          </div>
          <div className="metric-item">
            <span className="metric-label">Budget</span>
            <span className="metric-val">{((budget.total_ms || 0) / 1000).toFixed(1)}s</span>
            <span className="metric-hint">{budget.browser_actions_executed || 0} actions · {budget.confirmation_replays || 0} replays</span>
          </div>
        </div>
      </div>

      <div className="split-pane">
        <div className="card">
          <div className="card-header">
            <h2 className="card-title"><PlayCircle size={15} /> Closed-Loop Execution Timeline ({records.length})</h2>
            <span className="badge info">{p3.mode} · {p3.strategy}</span>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Iter</th>
                  <th>Test Intent</th>
                  <th>Verdict</th>
                  <th>Time</th>
                </tr>
              </thead>
              <tbody>
                {records.map((rec, idx) => (
                  <tr
                    key={rec.record_id || idx}
                    style={{
                      cursor: 'pointer',
                      background: idx === selectedRecordIdx ? 'var(--accent-soft)' : undefined,
                    }}
                    onClick={() => setSelectedRecordIdx(idx)}
                  >
                    <td className="mono">#{idx + 1}</td>
                    <td>
                      <div style={{ fontWeight: 500 }}>{rec.title}</div>
                      <div className="mono" style={{ fontSize: 11, color: 'var(--text-muted)' }}>
                        {rec.functionality_name} · {rec.testing_category} · {rec.verification_mode}
                      </div>
                    </td>
                    <td>
                      <span className={`badge ${verdictBadgeClass(rec.verdict)}`}>{rec.verdict}</span>
                      {rec.confirmation?.reproduced && <span className="badge err" style={{ marginLeft: 4 }}>2/2</span>}
                    </td>
                    <td className="mono">{((rec.observation?.budget?.total_ms || 0) / 1000).toFixed(1)}s</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        {activeRec && (
          <div className="card">
            <div className="card-header">
              <h3 className="card-title">Execution & Oracle Inspector</h3>
              <span className={`badge ${verdictBadgeClass(activeRec.verdict)}`}>{activeRec.verdict}</span>
            </div>
            <div className="card-body" style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div>
                <div style={{ fontWeight: 600 }}>{activeRec.title}</div>
                <div style={{ marginTop: 4, fontSize: 12.5, color: 'var(--text-secondary)' }}>
                  {activeRec.oracle_reason}
                </div>
                <div style={{ marginTop: 6, display: 'flex', flexWrap: 'wrap', gap: 6 }}>
                  <span className="badge">Runner: {activeRec.observation?.runner_status}</span>
                  <span className="badge">Auth: {activeRec.observation?.auth_context_used}</span>
                  <span className="badge">Mutation: {activeRec.observation?.mutation_scope || 'none'}</span>
                  {activeRec.failure_class !== 'none' && <span className="badge err">{activeRec.failure_class}</span>}
                </div>
              </div>

              {activeRec.confirmation?.attempted && (
                <div
                  style={{
                    padding: '9px 11px',
                    borderRadius: 6,
                    border: `1px solid ${activeRec.confirmation.reproduced ? 'var(--err-border)' : 'var(--warn-border)'}`,
                    background: activeRec.confirmation.reproduced ? 'var(--err-bg)' : 'var(--warn-bg)',
                    fontSize: 12,
                  }}
                >
                  <strong>
                    <ShieldAlert size={13} style={{ verticalAlign: 'middle' }} /> 2/2 Confirmation Gate (
                    {activeRec.confirmation.reproduced ? 'Reproduced 2/2' : 'Not Reproduced 1/2'}):
                  </strong>{' '}
                  {activeRec.confirmation.attribution_summary}
                  {activeRec.confirmation.server_state_caveat && (
                    <div style={{ marginTop: 4 }}>
                      <em>Server-state caveat: {activeRec.confirmation.server_state_caveat}</em>
                    </div>
                  )}
                </div>
              )}

              <div>
                <strong style={{ fontSize: 12 }}>7-Level Oracle Results ({(activeRec.oracle_results || []).length})</strong>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6, marginTop: 6 }}>
                  {(activeRec.oracle_results || []).map((o: any, i: number) => (
                    <div key={i} style={{ padding: '6px 9px', border: '1px solid var(--border)', borderRadius: 6, fontSize: 12 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                        <span className="mono">{o.oracle_level} · {o.check_kind}</span>
                        <span className={`badge ${o.status === 'passed' ? 'ok' : o.status === 'failed' ? 'err' : 'warn'}`}>
                          {o.status}
                        </span>
                      </div>
                      <div style={{ marginTop: 3, color: 'var(--text-secondary)' }}>{o.detail}</div>
                    </div>
                  ))}
                </div>
              </div>

              <div>
                <strong style={{ fontSize: 12 }}>Executed Browser Steps ({(activeRec.observation?.step_results || []).length})</strong>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginTop: 6 }}>
                  {(activeRec.observation?.step_results || []).map((s: any) => (
                    <div key={s.step_index} className="mono" style={{ fontSize: 11.5, padding: '4px 8px', background: 'var(--surface-subtle)', borderRadius: 4 }}>
                      {s.step_index}. <strong>{s.action}</strong> {s.control_label || s.target_route || ''}{' '}
                      {s.input_value_sanitized !== null && s.input_value_sanitized !== undefined ? `="${s.input_value_sanitized}"` : ''}{' '}
                      → <span className={`badge ${s.status === 'succeeded' ? 'ok' : 'err'}`}>{s.status}</span>{' '}
                      {s.resolved_locator_strategy ? `[${s.resolved_locator_strategy}]` : ''} ({s.timing_ms}ms)
                    </div>
                  ))}
                </div>
              </div>

              {activeTrace && (activeTrace.ranking_changes || []).length > 0 && (
                <div>
                  <strong style={{ fontSize: 12 }}>Adaptive Ranking Deltas After This Iteration</strong>
                  <div style={{ marginTop: 6, display: 'flex', flexDirection: 'column', gap: 4 }}>
                    {activeTrace.ranking_changes.map((rc: string, i: number) => (
                      <div key={i} className="mono" style={{ fontSize: 11.5, color: 'var(--info)' }}>
                        • {rc}
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {(activeRec.filtered_environmental_errors || []).length > 0 && (
                <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                  <CheckCircle2 size={12} style={{ verticalAlign: 'middle' }} /> Filtered environmental/recovery noise:{' '}
                  {activeRec.filtered_environmental_errors.join(' | ')}
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
