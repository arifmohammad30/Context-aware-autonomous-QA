import React from 'react'
import { ArrowRight, CheckCircle2, Database, Layers } from 'lucide-react'
import type {
  JobCreateRequest,
  JobState,
  NavSection,
  Neo4jStatus,
  RunBundle,
  SavedRunSummary,
} from '../types'
import { LauncherCard } from './LauncherCard'

interface OverviewPageProps {
  runs: SavedRunSummary[]
  selectedRun: RunBundle | null
  activeJob: JobState | null
  neo4j: Neo4jStatus | null
  launching: boolean
  onLaunch: (req: JobCreateRequest) => Promise<void>
  onCancel: (jobId: string) => Promise<void>
  onSelectRun: (runId: string) => void
  onNavigate: (sec: NavSection) => void
}

export function OverviewPage({
  runs,
  selectedRun,
  activeJob,
  neo4j,
  launching,
  onLaunch,
  onCancel,
  onSelectRun,
  onNavigate,
}: OverviewPageProps) {
  const p1 = selectedRun?.phase1
  const p2 = selectedRun?.phase2
  const p3 = selectedRun?.phase3
  const cov = p1?.coverage || {}
  const intents: any[] = p2?.ranked_intents || []
  const assertiveCount = intents.filter((i) => i.verification_mode === 'assertive').length
  const verdicts: Record<string, number> = p3?.verdict_counts || {}

  return (
    <>
      <LauncherCard
        runs={runs}
        activeJob={activeJob}
        onLaunch={onLaunch}
        onCancel={onCancel}
        onOpenRun={onSelectRun}
        launching={launching}
      />

      {selectedRun ? (
        <>
          <div className="card">
            <div className="card-header">
              <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                <Layers size={15} />
                <span style={{ fontWeight: 600 }}>Active Run:</span>
                <span className="mono">{selectedRun.run_id}</span>
                <span className={`badge ${selectedRun.origin_kind === 'live_run' ? 'ok' : 'info'}`}>
                  {selectedRun.origin_kind === 'live_run' ? 'Live Run' : 'Saved Research Run'}
                </span>
                <span className="badge">{p1?.architecture || 'unknown'}</span>
                <span className="badge">{p1?.mode || 'deterministic'}</span>
              </div>
              <select
                aria-label="Switch active run"
                className="select mono"
                style={{ width: 290 }}
                value={selectedRun.run_id}
                onChange={(e) => onSelectRun(e.target.value)}
              >
                {runs.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id} · {r.target_url.replace(/^https?:\/\//, '').slice(0, 32)}
                  </option>
                ))}
              </select>
            </div>
            <div className="card-body">
              <div style={{ fontSize: 13, color: 'var(--text-secondary)', marginBottom: 14 }}>
                <strong>Target:</strong> <span className="mono">{p1?.target_url}</span>
                {p1?.summary ? ` — ${p1.summary}` : ''}
              </div>

              <div className="kpi-grid">
                <div className="kpi-card">
                  <div className="kpi-label">Routes Visited</div>
                  <div className="kpi-value">
                    {cov.routes_visited ?? 0}/{cov.routes_discovered ?? 0}
                  </div>
                  <div className="kpi-sub">{p1?.templates?.length ?? 0} page templates</div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Functionalities</div>
                  <div className="kpi-value">{p1?.functionalities?.length ?? 0}</div>
                  <div className="kpi-sub">
                    {p1?.entities?.length ?? 0} entities · {p1?.api_endpoints?.length ?? 0} APIs
                  </div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Planned Intents</div>
                  <div className="kpi-value">{p2 ? intents.length : '—'}</div>
                  <div className="kpi-sub">
                    {p2 ? `${assertiveCount} assertive (${p2.strategy})` : 'Phase 2 not run yet'}
                  </div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Phase 3 Verdicts</div>
                  <div className="kpi-value">{p3 ? p3.iterations_completed : '—'}</div>
                  <div className="kpi-sub">
                    {p3
                      ? `${verdicts.passed || 0} passed · ${verdicts.validated_defect || 0} validated · ${verdicts.inconclusive || 0} inconclusive`
                      : 'Phase 3 not run yet'}
                  </div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Neo4j Graph</div>
                  <div className="kpi-value" style={{ fontSize: 16, marginTop: 8 }}>
                    <span className={`badge ${neo4j?.connected ? 'ok' : ''}`}>
                      <Database size={12} /> {neo4j?.connected ? 'Connected' : 'Offline'}
                    </span>
                  </div>
                  <div className="kpi-sub">Schema v{neo4j?.schema_version || '5.3.0'}</div>
                </div>
              </div>
            </div>
          </div>

          <div className="two-col">
            <div className="card">
              <div className="card-header">
                <h3 className="card-title">Three-Phase Pipeline Status</h3>
              </div>
              <div className="card-body" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div>
                    <strong>Phase 1 — Application Understanding</strong>
                    <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      {p1?.controls?.length ?? 0} controls · {p1?.workflows?.length ?? 0} workflows ·{' '}
                      {p1?.duration_seconds?.toFixed?.(1) ?? '0.0'}s
                    </div>
                  </div>
                  <button className="btn btn-sm" onClick={() => onNavigate('phase1')}>
                    Open <ArrowRight size={13} />
                  </button>
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div>
                    <strong>Phase 2 — Testing Intelligence</strong>
                    <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      {p2
                        ? `${p2.coverage_matrix?.total_applicable_cells ?? 0} applicable cells · ${intents.length} feasible intents`
                        : 'Not generated for this run yet'}
                    </div>
                  </div>
                  <button className="btn btn-sm" onClick={() => onNavigate('phase2')}>
                    Open <ArrowRight size={13} />
                  </button>
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                  <div>
                    <strong>Phase 3 — Execution & Defect Validation</strong>
                    <div style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                      {p3
                        ? `${p3.iterations_completed} iterations · termination: ${p3.termination_reason}`
                        : 'Not executed for this run yet'}
                    </div>
                  </div>
                  <button className="btn btn-sm" onClick={() => onNavigate('phase3')}>
                    Open <ArrowRight size={13} />
                  </button>
                </div>
              </div>
            </div>

            <div className="card">
              <div className="card-header">
                <h3 className="card-title">Recent Runs ({runs.length})</h3>
                <button className="btn btn-ghost btn-sm" onClick={() => onNavigate('history')}>
                  View All
                </button>
              </div>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Run ID</th>
                      <th>Target</th>
                      <th>Origin</th>
                      <th>Phases</th>
                    </tr>
                  </thead>
                  <tbody>
                    {runs.slice(0, 5).map((r) => (
                      <tr
                        key={r.run_id}
                        style={{ cursor: 'pointer' }}
                        onClick={() => onSelectRun(r.run_id)}
                      >
                        <td className="mono">{r.run_id}</td>
                        <td className="mono">{r.target_url.replace(/^https?:\/\//, '').slice(0, 28)}</td>
                        <td>
                          <span className={`badge ${r.origin_kind === 'live_run' ? 'ok' : 'info'}`}>
                            {r.origin_kind === 'live_run' ? 'Live' : 'Research'}
                          </span>
                        </td>
                        <td>
                          <span className="badge ok">P1</span>{' '}
                          {r.has_phase2 && <span className="badge info">P2</span>}{' '}
                          {r.has_phase3 && <span className="badge warn">P3</span>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </>
      ) : (
        <div className="card">
          <div className="empty-state">
            <CheckCircle2 size={24} style={{ marginBottom: 8 }} />
            <div>No runs loaded yet. Launch a new run above or select one from Run History.</div>
          </div>
        </div>
      )}
    </>
  )
}
