import React, { useState } from 'react'
import {
  ArrowRight,
  ChevronDown,
  ChevronUp,
  Compass,
  Eye,
  MonitorPlay,
  Play,
  PlayCircle,
  Sparkles,
  Square,
  Terminal,
} from 'lucide-react'
import { api } from '../api'
import type {
  JobCreateRequest,
  JobState,
  NavSection,
  Neo4jStatus,
  RunBundle,
  SavedRunSummary,
  WorkflowMode,
} from '../types'

interface OverviewPageProps {
  runs: SavedRunSummary[]
  selectedRun: RunBundle | null
  activeJob: JobState | null
  neo4j: Neo4jStatus | null
  launching: boolean
  onLaunch: (req: JobCreateRequest) => Promise<void>
  onCancel: (jobId: string) => Promise<void>
  onSelectRun: (runId: string) => void
  onNavigate: (section: NavSection) => void
}

const BENCHMARK_PRESETS: { label: string; url: string; user?: string; pass?: string }[] = [
  { label: 'UI Testing Playground (Local :8101)', url: 'http://127.0.0.1:8101' },
  { label: 'OWASP Juice Shop (Local :8102)', url: 'http://127.0.0.1:8102' },
  { label: 'SauceDemo (Local :8103)', url: 'http://127.0.0.1:8103', user: 'standard_user', pass: 'secret_sauce' },
  { label: 'Cypress Real World App (Local :8104)', url: 'http://127.0.0.1:8104/signin', user: 'Heath93', pass: 's3cret' },
  { label: 'Playwright TodoMVC', url: 'https://demo.playwright.dev/todomvc/#/' },
  { label: 'Practice Test Automation Login', url: 'https://practicetestautomation.com/practice-test-login/', user: 'student', pass: 'Password123' },
  { label: 'The Internet (Herokuapp)', url: 'https://the-internet.herokuapp.com/' },
  { label: 'Books to Scrape', url: 'https://books.toscrape.com/' },
  { label: 'AutomationExercise', url: 'https://automationexercise.com/' },
  { label: 'DemoBlaze', url: 'https://www.demoblaze.com/' },
  { label: 'ParaBank', url: 'https://parabank.parasoft.com/parabank/index.htm' },
  { label: 'OrangeHRM Demo', url: 'https://opensource-demo.orangehrmlive.com/web/index.php/auth/login', user: 'Admin', pass: 'admin123' },
  { label: 'ExpandTesting Practice', url: 'https://practice.expandtesting.com/' },
  { label: 'Restful Booker Platform', url: 'https://automationintesting.online/' },
  { label: 'DemoQA', url: 'https://demoqa.com/' },
  { label: 'UltimateQA Complicated Page', url: 'https://ultimateqa.com/complicated-page' },
]

const WORKFLOW_MODES: { id: WorkflowMode; label: string }[] = [
  { id: 'phase1_only', label: 'Phase 1 · Model' },
  { id: 'phase1_and_2', label: 'Phase 1 + 2 · Plan' },
  { id: 'full_closed_loop', label: 'Full Autonomous (1–3)' },
  { id: 'phase2_from_saved', label: 'Plan Saved' },
  { id: 'phase3_from_saved', label: 'Execute Saved' },
]

export function OverviewPage({
  runs,
  selectedRun,
  activeJob,
  launching,
  onLaunch,
  onCancel,
  onSelectRun,
  onNavigate,
}: OverviewPageProps) {
  const [workflowMode, setWorkflowMode] = useState<WorkflowMode>('phase1_and_2')
  const [targetUrl, setTargetUrl] = useState('https://demo.playwright.dev/todomvc/#/')
  const [savedRunId, setSavedRunId] = useState('')
  const [mode, setMode] = useState<'deterministic' | 'hybrid'>('deterministic')
  const [strategy, setStrategy] = useState<'adaptive' | 'risk_only' | 'coverage_only' | 'random'>('adaptive')
  const [watchBrowser, setWatchBrowser] = useState(false)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [maxP1Actions, setMaxP1Actions] = useState(30)
  const [maxP1Duration, setMaxP1Duration] = useState(60)
  const [maxP3Iterations, setMaxP3Iterations] = useState(4)
  const [maxP3Duration, setMaxP3Duration] = useState(90)
  const [persistNeo4j, setPersistNeo4j] = useState(false)
  const [useHistoricalMemory, setUseHistoricalMemory] = useState(false)
  const [allowActiveSecurity, setAllowActiveSecurity] = useState(false)
  const [formErr, setFormErr] = useState<string | null>(null)

  const needsUrl = ['phase1_only', 'phase1_and_2', 'full_closed_loop'].includes(workflowMode)
  const isJobRunning = Boolean(activeJob && ['queued', 'running', 'cancelling'].includes(activeJob.status))

  function applyPreset(url: string) {
    const p = BENCHMARK_PRESETS.find((x) => x.url === url)
    if (!p) return
    setTargetUrl(p.url)
    setUsername(p.user || '')
    setPassword(p.pass || '')
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setFormErr(null)
    if (needsUrl && !targetUrl.trim().startsWith('http')) {
      setFormErr('Enter a valid http:// or https:// target URL.')
      return
    }
    if (!needsUrl && !savedRunId) {
      setFormErr('Select a saved run to continue from.')
      return
    }
    try {
      await onLaunch({
        workflow_mode: workflowMode,
        target_url: needsUrl ? targetUrl.trim() : undefined,
        saved_run_id: !needsUrl ? savedRunId : undefined,
        mode,
        strategy,
        username: username.trim() || undefined,
        password: password || undefined,
        max_p1_actions: maxP1Actions,
        max_p1_duration: maxP1Duration,
        max_p3_iterations: maxP3Iterations,
        max_p3_duration: maxP3Duration,
        allow_active_security: allowActiveSecurity,
        persist_neo4j: persistNeo4j,
        use_historical_memory: useHistoricalMemory,
        headless: !watchBrowser,
      })
    } catch (err: any) {
      setFormErr(err?.message || 'Failed to launch job.')
    }
  }

  const lm = activeJob?.live_metrics || {}
  const pct =
    lm.max_actions && lm.max_actions > 0
      ? Math.min(100, Math.round(((lm.actions_attempted || 0) / lm.max_actions) * 100))
      : activeJob?.status === 'completed'
        ? 100
        : 0

  const p1 = selectedRun?.phase1
  const p2 = selectedRun?.phase2
  const p3 = selectedRun?.phase3

  return (
    <>
      <div className="hero-split">
        {/* LEFT: Clean Launch Studio */}
        <div className="card">
          <div className="card-header">
            <h2 className="card-title"><Play size={15} /> Launch Autonomous Test</h2>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setShowAdvanced((s) => !s)}
            >
              {showAdvanced ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
              Advanced
            </button>
          </div>
          <form className="card-body" onSubmit={handleSubmit} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
            <div className="preset-row">
              {WORKFLOW_MODES.map((w) => (
                <button
                  key={w.id}
                  type="button"
                  className={`preset-btn ${workflowMode === w.id ? 'active' : ''}`}
                  onClick={() => setWorkflowMode(w.id)}
                >
                  {w.label}
                </button>
              ))}
            </div>

            {needsUrl ? (
              <>
                <div className="field">
                  <label htmlFor="target-url">Target Application URL</label>
                  <input
                    id="target-url"
                    className="input"
                    value={targetUrl}
                    onChange={(e) => setTargetUrl(e.target.value)}
                    placeholder="https://example.com"
                  />
                </div>
                <div className="field">
                  <label htmlFor="benchmark-picker">Quick Fill Benchmark App (16 Ready)</label>
                  <select
                    id="benchmark-picker"
                    className="select"
                    value=""
                    onChange={(e) => e.target.value && applyPreset(e.target.value)}
                  >
                    <option value="">Choose a benchmark application to fill URL & demo creds…</option>
                    {BENCHMARK_PRESETS.map((b) => (
                      <option key={b.url} value={b.url}>
                        {b.label}
                      </option>
                    ))}
                  </select>
                </div>
              </>
            ) : (
              <div className="field">
                <label htmlFor="saved-run-select">Saved Application Model</label>
                <select
                  id="saved-run-select"
                  className="select"
                  value={savedRunId}
                  onChange={(e) => setSavedRunId(e.target.value)}
                >
                  <option value="">Select a saved run…</option>
                  {runs.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {r.run_id} — {r.target_url} ({r.templates_count}t, {r.functionalities_count}f)
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div className="grid-2">
              <div className="field">
                <label htmlFor="op-mode">Operating Mode</label>
                <select
                  id="op-mode"
                  className="select"
                  value={mode}
                  onChange={(e) => setMode(e.target.value as 'deterministic' | 'hybrid')}
                >
                  <option value="deterministic">Deterministic (Fast, No LLM)</option>
                  <option value="hybrid">Hybrid (Playwright + LLM)</option>
                </select>
              </div>
              <div className="field">
                <label>Live Visibility</label>
                <label className={`toggle-chip ${watchBrowser ? 'active' : ''}`}>
                  <input
                    type="checkbox"
                    checked={watchBrowser}
                    onChange={(e) => setWatchBrowser(e.target.checked)}
                    style={{ margin: 0 }}
                  />
                  <Eye size={14} />
                  <span>Open Visible Browser</span>
                </label>
              </div>
            </div>

            {showAdvanced && (
              <div
                style={{
                  borderTop: '1px solid var(--border)',
                  paddingTop: 12,
                  display: 'flex',
                  flexDirection: 'column',
                  gap: 12,
                }}
              >
                <div className="grid-3">
                  <div className="field">
                    <label>Username</label>
                    <input className="input" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Optional" />
                  </div>
                  <div className="field">
                    <label>Password (never stored)</label>
                    <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Optional" />
                  </div>
                  <div className="field">
                    <label>Prioritization Strategy</label>
                    <select className="select" value={strategy} onChange={(e) => setStrategy(e.target.value as any)}>
                      <option value="adaptive">Adaptive (Dual-RAG)</option>
                      <option value="risk_only">Risk Only</option>
                      <option value="coverage_only">Coverage Only</option>
                      <option value="random">Random Baseline</option>
                    </select>
                  </div>
                </div>
                <div className="grid-2">
                  <div className="field">
                    <label>Phase 1 Actions / Duration (s)</label>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <input className="input" type="number" min={5} max={250} value={maxP1Actions} onChange={(e) => setMaxP1Actions(Number(e.target.value))} />
                      <input className="input" type="number" min={10} max={300} value={maxP1Duration} onChange={(e) => setMaxP1Duration(Number(e.target.value))} />
                    </div>
                  </div>
                  <div className="field">
                    <label>Phase 3 Iterations / Duration (s)</label>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <input className="input" type="number" min={1} max={50} value={maxP3Iterations} onChange={(e) => setMaxP3Iterations(Number(e.target.value))} />
                      <input className="input" type="number" min={15} max={300} value={maxP3Duration} onChange={(e) => setMaxP3Duration(Number(e.target.value))} />
                    </div>
                  </div>
                </div>
                <div style={{ display: 'flex', gap: 14, flexWrap: 'wrap', fontSize: 12.5 }}>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <input type="checkbox" checked={persistNeo4j} onChange={(e) => setPersistNeo4j(e.target.checked)} />
                    Persist to Neo4j
                  </label>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <input type="checkbox" checked={useHistoricalMemory} onChange={(e) => setUseHistoricalMemory(e.target.checked)} />
                    Cross-Run Defect Memory
                  </label>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                    <input type="checkbox" checked={allowActiveSecurity} onChange={(e) => setAllowActiveSecurity(e.target.checked)} />
                    Active Security Probes
                  </label>
                </div>
              </div>
            )}

            {formErr && <div className="banner-err">{formErr}</div>}

            <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
              {isJobRunning ? (
                <button type="button" className="btn btn-danger" style={{ flex: 1 }} onClick={() => activeJob && onCancel(activeJob.job_id)}>
                  <Square size={14} /> Stop Active Run
                </button>
              ) : (
                <button type="submit" className="btn btn-primary" style={{ flex: 1 }} disabled={launching}>
                  <Play size={14} /> {launching ? 'Launching…' : 'Start Run'}
                </button>
              )}
            </div>
          </form>
        </div>

        {/* RIGHT: Live Browser Preview & Real-Time Exploration Monitor */}
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">
              <MonitorPlay size={15} /> Live Exploration Monitor
            </h2>
            {activeJob ? (
              <span className={`badge ${activeJob.status === 'completed' ? 'ok' : activeJob.status === 'failed' ? 'err' : 'info'}`}>
                {isJobRunning && <span className="live-dot-pulse" />}
                {activeJob.status} · {activeJob.current_stage}
              </span>
            ) : (
              <span className="badge">Ready</span>
            )}
          </div>

          <div className="card-body" style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            {/* Live Viewport Frame */}
            <div style={{ border: '1px solid var(--border)', borderRadius: 8, overflow: 'hidden' }}>
              <div className="live-viewport-bar">
                <span className="mono" style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', maxWidth: '75%' }}>
                  {lm.current_url || activeJob?.target_url || selectedRun?.phase1?.target_url || 'Waiting for browser session…'}
                </span>
                <span className="mono" style={{ color: 'var(--text-muted)' }}>
                  {lm.actions_attempted !== undefined ? `Action ${lm.actions_attempted}/${lm.max_actions || '?'}` : activeJob ? `${activeJob.elapsed_seconds.toFixed(1)}s` : 'Idle'}
                </span>
              </div>
              <div className="live-viewport-box">
                {activeJob && (activeJob.live_frame_seq || 0) > 0 ? (
                  <img
                    src={api.jobScreenshotUrl(activeJob.job_id, activeJob.live_frame_seq || 0)}
                    alt="Live Playwright browser viewport"
                  />
                ) : (
                  <div style={{ textAlign: 'center', padding: 24, color: 'var(--text-muted)', fontSize: 13 }}>
                    <MonitorPlay size={28} style={{ opacity: 0.45, marginBottom: 8 }} />
                    <div>
                      {isJobRunning
                        ? 'Launching Playwright browser & capturing live frames…'
                        : 'Start a run to watch live browser frames and step-by-step discovery here.'}
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* Live Progress Bar & Counters */}
            {activeJob && (
              <>
                <div className="progress-track">
                  <div className="progress-fill" style={{ width: `${pct}%` }} />
                </div>
                <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', fontSize: 12 }}>
                  <span className="badge">Routes: {lm.routes_visited ?? p1?.visited_routes?.length ?? 0}</span>
                  <span className="badge">Templates: {lm.templates ?? p1?.templates?.length ?? 0}</span>
                  <span className="badge">States: {lm.substates ?? p1?.substates?.length ?? 0}</span>
                  <span className="badge">Controls: {lm.controls ?? p1?.controls?.length ?? 0}</span>
                  <span className="badge">APIs: {lm.apis ?? p1?.api_endpoints?.length ?? 0}</span>
                </div>
              </>
            )}

            {/* Quick Open Completed Phase Buttons */}
            {activeJob?.run_id && activeJob.status === 'completed' && (
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <button
                  className="btn btn-primary btn-sm"
                  onClick={() => {
                    onSelectRun(activeJob.run_id!)
                    onNavigate('phase1')
                  }}
                >
                  <Compass size={13} /> Open Phase 1 Model <ArrowRight size={13} />
                </button>
                {activeJob.plan_id && (
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      onSelectRun(activeJob.run_id!)
                      onNavigate('phase2')
                    }}
                  >
                    <Sparkles size={13} /> Phase 2 Plan
                  </button>
                )}
                {activeJob.report_id && (
                  <button
                    className="btn btn-sm"
                    onClick={() => {
                      onSelectRun(activeJob.run_id!)
                      onNavigate('phase3')
                    }}
                  >
                    <PlayCircle size={13} /> Phase 3 Results
                  </button>
                )}
              </div>
            )}

            {/* Live Action Stream Log */}
            {activeJob && (
              <div>
                <div style={{ fontSize: 11.5, fontWeight: 600, color: 'var(--text-muted)', marginBottom: 6, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <Terminal size={12} /> LIVE EVENT STREAM ({activeJob.stage_logs.length})
                </div>
                <div className="log-box">
                  {[...activeJob.stage_logs].reverse().map((l, idx) => (
                    <div key={idx} className="log-row">
                      <span style={{ color: 'var(--text-muted)' }}>{l.timestamp.slice(11, 19)}</span>
                      <span style={{ color: 'var(--accent)', fontWeight: 600 }}>{l.stage}</span>
                      <span>{l.message}</span>
                    </div>
                  ))}
                </div>
                {activeJob.error && <div className="banner-err" style={{ marginTop: 8 }}>{activeJob.error}</div>}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Active Run Summary Snapshot */}
      {selectedRun && p1 && (
        <div className="kpi-grid">
          <div className="kpi-card" style={{ cursor: 'pointer' }} onClick={() => onNavigate('phase1')}>
            <div className="kpi-label">Phase 1 · Routes & States</div>
            <div className="kpi-value">
              {p1.coverage?.routes_visited ?? p1.templates?.length ?? 0}/{p1.coverage?.routes_discovered ?? p1.templates?.length ?? 0}
            </div>
            <div className="kpi-sub">
              {p1.templates?.length ?? 0} templates · {p1.substates?.length ?? 0} states · {p1.controls?.length ?? 0} controls
            </div>
          </div>
          <div className="kpi-card" style={{ cursor: 'pointer' }} onClick={() => onNavigate('phase1')}>
            <div className="kpi-label">Phase 1 · Domain Model</div>
            <div className="kpi-value">{p1.functionalities?.length ?? 0} funcs</div>
            <div className="kpi-sub">
              {p1.entities?.length ?? 0} entities · {p1.workflows?.length ?? 0} workflows · {p1.api_endpoints?.length ?? 0} APIs
            </div>
          </div>
          <div className="kpi-card" style={{ cursor: 'pointer' }} onClick={() => onNavigate('phase2')}>
            <div className="kpi-label">Phase 2 · Test Plan</div>
            <div className="kpi-value">{p2 ? p2.ranked_intents?.length ?? 0 : '—'}</div>
            <div className="kpi-sub">
              {p2
                ? `${(p2.ranked_intents || []).filter((i: any) => i.verification_mode === 'assertive').length} assertive · ${p2.strategy}`
                : 'Click to generate test plan'}
            </div>
          </div>
          <div className="kpi-card" style={{ cursor: 'pointer' }} onClick={() => onNavigate('phase3')}>
            <div className="kpi-label">Phase 3 · Execution</div>
            <div className="kpi-value">{p3 ? p3.iterations_completed ?? 0 : '—'}</div>
            <div className="kpi-sub">
              {p3
                ? `${p3.verdict_counts?.passed ?? 0} passed · ${p3.verdict_counts?.validated_defect ?? 0} defects`
                : 'Click to execute autonomous loop'}
            </div>
          </div>
        </div>
      )}

      {/* Compact Recent Runs Table */}
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">Recent Runs ({runs.length})</h2>
          <button className="btn btn-sm" onClick={() => onNavigate('history')}>
            View All Runs
          </button>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Run ID</th>
                <th>Target Application</th>
                <th>Mode</th>
                <th>Phase 1 Model</th>
                <th>Phases</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {runs.slice(0, 6).map((r) => (
                <tr key={r.run_id} style={{ background: selectedRun?.run_id === r.run_id ? 'var(--accent-soft)' : undefined }}>
                  <td className="mono">{r.run_id}</td>
                  <td>
                    <div style={{ fontWeight: 500 }}>{r.target_url.replace(/^https?:\/\//, '').slice(0, 48)}</div>
                    <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>
                      {r.architecture} · {r.domain}
                    </div>
                  </td>
                  <td>
                    <span className={`badge ${r.origin_kind === 'live_run' ? 'ok' : ''}`}>
                      {r.origin_kind === 'live_run' ? 'Live' : 'Saved'} · {r.mode}
                    </span>
                  </td>
                  <td className="mono">
                    {r.templates_count}t · {r.functionalities_count}f · {r.entities_count}e · {r.apis_count} APIs
                  </td>
                  <td>
                    <div style={{ display: 'flex', gap: 4 }}>
                      <span className="badge ok">P1</span>
                      {r.has_phase2 && <span className="badge info">P2</span>}
                      {r.has_phase3 && <span className="badge warn">P3</span>}
                    </div>
                  </td>
                  <td>
                    <button
                      className="btn btn-sm"
                      onClick={() => {
                        onSelectRun(r.run_id)
                        onNavigate('phase1')
                      }}
                    >
                      Inspect Model →
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}
