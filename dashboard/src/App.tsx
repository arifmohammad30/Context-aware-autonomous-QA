import React, { useCallback, useEffect, useState } from 'react'
import {
  BookOpen,
  ChevronDown,
  ChevronUp,
  Eye,
  GitBranch,
  History,
  MonitorPlay,
  Play,
  Plus,
  Square,
} from 'lucide-react'
import { api } from './api'
import { DefectCenterPage } from './components/DefectCenterPage'
import { KnowledgeBasesPage } from './components/KnowledgeBasesPage'
import { KnowledgeGraphPage } from './components/KnowledgeGraphPage'
import { Phase1Page } from './components/Phase1Page'
import { Phase2Page } from './components/Phase2Page'
import { Phase3Page } from './components/Phase3Page'
import { RunHistoryPage } from './components/RunHistoryPage'
import type {
  HealthResponse,
  JobCreateRequest,
  JobState,
  KnowledgeBaseResponse,
  Neo4jStatus,
  RunBundle,
  SavedRunSummary,
  WorkflowMode,
} from './types'

type ViewMode = 'phase1' | 'phase2' | 'phase3' | 'graph' | 'defects' | 'kb' | 'history'

const LS_RUN = 'qa_v5_selected_run_id'
const LS_JOB = 'qa_v5_active_job_id'
const LS_VIEW = 'qa_v5_active_view'

export default function App() {
  const [view, setView] = useState<ViewMode>(() => {
    const saved = localStorage.getItem(LS_VIEW) as ViewMode | null
    return saved && ['phase1', 'phase2', 'phase3', 'graph', 'defects', 'kb', 'history'].includes(saved)
      ? saved
      : 'phase1'
  })

  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [neo4j, setNeo4j] = useState<Neo4jStatus | null>(null)
  const [kb, setKb] = useState<KnowledgeBaseResponse | null>(null)
  const [runs, setRuns] = useState<SavedRunSummary[]>([])
  const [selectedRun, setSelectedRun] = useState<RunBundle | null>(null)
  const [activeJob, setActiveJob] = useState<JobState | null>(null)
  const [globalError, setGlobalError] = useState<string | null>(null)

  // Clean collapsible launcher state — closed by default once a run exists so screen has ONE focal point
  const [showLauncher, setShowLauncher] = useState<boolean>(false)
  const [phase3Tab, setPhase3Tab] = useState<'execution' | 'defects'>('execution')
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [url, setUrl] = useState('http://127.0.0.1:8101')
  const [workflowMode, setWorkflowMode] = useState<WorkflowMode>('phase1_and_2')
  const [mode, setMode] = useState<'deterministic' | 'hybrid'>('deterministic')
  const [watchBrowser, setWatchBrowser] = useState(false)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [maxP1Actions, setMaxP1Actions] = useState(30)
  const [maxP1Duration, setMaxP1Duration] = useState(60)
  const [maxP3Iterations, setMaxP3Iterations] = useState(4)
  const [persistNeo4j, setPersistNeo4j] = useState(false)
  const [launching, setLaunching] = useState(false)

  useEffect(() => {
    localStorage.setItem(LS_VIEW, view)
  }, [view])

  const loadRun = useCallback(async (runId: string) => {
    try {
      const bundle = await api.getRun(runId)
      setSelectedRun(bundle)
      localStorage.setItem(LS_RUN, runId)
      setGlobalError(null)
    } catch (err: any) {
      localStorage.removeItem(LS_RUN)
      setGlobalError(`Could not load run ${runId}: ${err?.message || 'error'}`)
    }
  }, [])

  // Initial hydration + persistent state restoration
  useEffect(() => {
    let cancelled = false
    async function init() {
      try {
        const [h, n, rList, kbData] = await Promise.all([
          api.health(),
          api.neo4jStatus(),
          api.listRuns(),
          api.getKnowledgeBases(),
        ])
        if (cancelled) return
        setHealth(h)
        setNeo4j(n)
        setRuns(rList)
        setKb(kbData)
        setGlobalError(null)

        // Restore active job if still present in backend
        const savedJobId = localStorage.getItem(LS_JOB)
        if (savedJobId) {
          try {
            const j = await api.getJob(savedJobId)
            if (!cancelled) setActiveJob(j)
          } catch {
            localStorage.removeItem(LS_JOB)
          }
        }

        // Restore selected run (or load most recent live run)
        const savedRunId = localStorage.getItem(LS_RUN)
        if (savedRunId && rList.some((r) => r.run_id === savedRunId)) {
          await loadRun(savedRunId)
        } else if (rList.length > 0) {
          const latest = rList.find((r) => r.origin_kind === 'live_run') || rList[0]
          await loadRun(latest.run_id)
        }
      } catch (err: any) {
        if (!cancelled) {
          setHealth(null)
          setGlobalError(`Backend API unreachable (${err?.message || 'connection refused'}). Start FastAPI on port 8000.`)
        }
      }
    }
    init()
    return () => {
      cancelled = true
    }
  }, [loadRun])

  // Poll active running job every 750ms
  useEffect(() => {
    if (!activeJob || !['queued', 'running', 'cancelling'].includes(activeJob.status)) return
    const timer = window.setInterval(async () => {
      try {
        const updated = await api.getJob(activeJob.job_id)
        setActiveJob(updated)
        if (['completed', 'cancelled', 'failed'].includes(updated.status)) {
          const rList = await api.listRuns()
          setRuns(rList)
          if (updated.run_id) {
            await loadRun(updated.run_id)
          }
          const n = await api.neo4jStatus()
          setNeo4j(n)
        }
      } catch {
        // ignore transient poll errors
      }
    }, 750)
    return () => window.clearInterval(timer)
  }, [activeJob, loadRun])

  async function startJob(req: JobCreateRequest, nextView: ViewMode = 'phase1') {
    setLaunching(true)
    setGlobalError(null)
    try {
      const job = await api.createJob(req)
      setActiveJob(job)
      localStorage.setItem(LS_JOB, job.job_id)
      setShowLauncher(false)
      setView(nextView)
    } catch (err: any) {
      setGlobalError(err?.message || 'Failed to start job')
    } finally {
      setLaunching(false)
    }
  }

  async function handleStartExploration(e: React.FormEvent) {
    e.preventDefault()
    if (!url.trim().startsWith('http')) {
      setGlobalError('Enter a valid http:// or https:// target URL.')
      return
    }
    await startJob(
      {
        workflow_mode: workflowMode,
        target_url: url.trim(),
        mode,
        strategy: 'adaptive',
        username: username.trim() || undefined,
        password: password || undefined,
        max_p1_actions: maxP1Actions,
        max_p1_duration: maxP1Duration,
        max_p3_iterations: maxP3Iterations,
        max_p3_duration: 90,
        allow_active_security: false,
        persist_neo4j: persistNeo4j,
        use_historical_memory: false,
        headless: !watchBrowser,
      },
      'phase1',
    )
  }

  async function handleContinuePhase2(runId: string) {
    await startJob(
      {
        workflow_mode: 'phase2_from_saved',
        saved_run_id: runId,
        mode,
        strategy: 'adaptive',
        max_p1_actions: 30,
        max_p1_duration: 60,
        max_p3_iterations: maxP3Iterations,
        max_p3_duration: 90,
        allow_active_security: false,
        persist_neo4j: persistNeo4j,
        use_historical_memory: false,
        headless: !watchBrowser,
      },
      'phase2',
    )
  }

  async function handleContinuePhase3(runId: string) {
    await startJob(
      {
        workflow_mode: 'phase3_from_saved',
        saved_run_id: runId,
        mode,
        strategy: 'adaptive',
        max_p1_actions: 30,
        max_p1_duration: 60,
        max_p3_iterations: maxP3Iterations,
        max_p3_duration: 90,
        allow_active_security: false,
        persist_neo4j: persistNeo4j,
        use_historical_memory: false,
        headless: !watchBrowser,
      },
      'phase3',
    )
  }

  async function handleRunSingleIntent(runId: string, intentId: string) {
    await startJob(
      {
        workflow_mode: 'single_intent',
        saved_run_id: runId,
        intent_id: intentId,
        mode,
        strategy: 'adaptive',
        max_p1_actions: 30,
        max_p1_duration: 60,
        max_p3_iterations: 1,
        max_p3_duration: 60,
        allow_active_security: false,
        persist_neo4j: false,
        use_historical_memory: false,
        headless: !watchBrowser,
      },
      'phase3',
    )
  }

  const isJobRunning = Boolean(activeJob && ['queued', 'running', 'cancelling'].includes(activeJob.status))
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
      {/* Clean Top Bar (V4.1 style) */}
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand-group" onClick={() => setView('phase1')}>
            <div className="brand-logo">QA</div>
            <div>
              <h1 className="brand-title">QA-Engine</h1>
              <div className="brand-sub">Autonomous Web Testing Platform</div>
            </div>
          </div>

          <div className="topbar-actions">
            <button
              className={`btn btn-sm ${showLauncher ? 'btn-primary' : ''}`}
              onClick={() => setShowLauncher((s) => !s)}
            >
              <Plus size={14} /> New Run
            </button>
            <button className={`btn btn-sm ${view === 'graph' ? 'btn-primary' : ''}`} onClick={() => setView('graph')}>
              <GitBranch size={14} /> Graph
            </button>
            <button className={`btn btn-sm ${view === 'kb' ? 'btn-primary' : ''}`} onClick={() => setView('kb')}>
              <BookOpen size={14} /> Knowledge Bases
            </button>
            <button className={`btn btn-sm ${view === 'history' ? 'btn-primary' : ''}`} onClick={() => setView('history')}>
              <History size={14} /> Saved Runs ({runs.length})
            </button>
            <span className="badge" title="Backend & Neo4j Status">
              <span className={`status-dot ${health?.status === 'ok' ? 'ok' : 'err'}`} />
              API
              <span style={{ opacity: 0.4 }}>·</span>
              <span className={`status-dot ${neo4j?.connected ? 'ok' : 'warn'}`} />
              Neo4j
            </span>
          </div>
        </div>
      </header>

      <main className="layout">
        {globalError && <div className="banner-err">{globalError}</div>}

        {/* Collapsible Clean Launcher (auto-collapses after launch) */}
        {showLauncher && (
          <section className="card">
            <div className="card-header">
              <h2 className="card-title"><Play size={15} /> Start Autonomous Exploration & Testing</h2>
              <button type="button" className="btn btn-sm" onClick={() => setShowAdvanced((s) => !s)}>
                {showAdvanced ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                Advanced
              </button>
            </div>
            <form className="card-body" onSubmit={handleStartExploration} style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              <div className="grid-3">
                <div className="field" style={{ gridColumn: 'span 2' }}>
                  <label htmlFor="target-url">Target Application URL</label>
                  <input
                    id="target-url"
                    className="input"
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                    placeholder="http://127.0.0.1:8101"
                  />
                </div>
                <div className="field">
                  <label htmlFor="workflow-select">Workflow</label>
                  <select
                    id="workflow-select"
                    className="select"
                    value={workflowMode}
                    onChange={(e) => setWorkflowMode(e.target.value as WorkflowMode)}
                  >
                    <option value="phase1_only">Phase 1 Only (Model)</option>
                    <option value="phase1_and_2">Phase 1 + Phase 2 (Model & Plan)</option>
                    <option value="full_closed_loop">Full Autonomous (Phases 1–3)</option>
                  </select>
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 14, flexWrap: 'wrap' }}>
                  <select
                    className="select"
                    style={{ width: 'auto' }}
                    value={mode}
                    onChange={(e) => setMode(e.target.value as 'deterministic' | 'hybrid')}
                  >
                    <option value="deterministic">Deterministic Mode</option>
                    <option value="hybrid">Hybrid Mode (LLM)</option>
                  </select>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13, cursor: 'pointer' }}>
                    <input type="checkbox" checked={watchBrowser} onChange={(e) => setWatchBrowser(e.target.checked)} />
                    <Eye size={14} /> Open Visible Browser
                  </label>
                </div>

                <button type="submit" className="btn btn-primary" disabled={launching || isJobRunning}>
                  <Play size={14} /> {launching ? 'Starting…' : 'Start Run'}
                </button>
              </div>

              {showAdvanced && (
                <div style={{ borderTop: '1px solid var(--border)', paddingTop: 12 }} className="grid-3">
                  <div className="field">
                    <label>Username (optional)</label>
                    <input className="input" value={username} onChange={(e) => setUsername(e.target.value)} />
                  </div>
                  <div className="field">
                    <label>Password (never saved)</label>
                    <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
                  </div>
                  <div className="field">
                    <label>Phase 1 Actions / Duration (s) / P3 Iters</label>
                    <div style={{ display: 'flex', gap: 6 }}>
                      <input className="input" type="number" min={5} max={250} value={maxP1Actions} onChange={(e) => setMaxP1Actions(Number(e.target.value))} />
                      <input className="input" type="number" min={10} max={300} value={maxP1Duration} onChange={(e) => setMaxP1Duration(Number(e.target.value))} />
                      <input className="input" type="number" min={1} max={30} value={maxP3Iterations} onChange={(e) => setMaxP3Iterations(Number(e.target.value))} />
                    </div>
                  </div>
                  <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, fontSize: 13 }}>
                    <input type="checkbox" checked={persistNeo4j} onChange={(e) => setPersistNeo4j(e.target.checked)} />
                    Persist to Neo4j
                  </label>
                </div>
              )}
            </form>
          </section>
        )}

        {/* Clean 3-Phase Stepper Bar (V4.1 style) */}
        <nav className="phase-steps" aria-label="Three-phase pipeline">
          <button
            className={`phase-btn ${view === 'phase1' ? 'active' : ''} ${p1 ? 'done' : ''}`}
            onClick={() => setView('phase1')}
          >
            <div className="phase-num">1</div>
            <div>
              <div className="phase-title">Application Modeling</div>
              <div className="phase-sub">
                {p1
                  ? `${p1.templates?.length ?? 0} templates · ${p1.functionalities?.length ?? 0} functionalities`
                  : 'Explore & understand target app'}
              </div>
            </div>
          </button>

          <button
            className={`phase-btn ${view === 'phase2' ? 'active' : ''} ${p2 ? 'done' : ''}`}
            onClick={() => setView('phase2')}
          >
            <div className="phase-num">2</div>
            <div>
              <div className="phase-title">Next-Test Selection</div>
              <div className="phase-sub">
                {p2 ? `${p2.ranked_intents?.length ?? 0} prioritized test intents` : 'Generate knowledge-driven plan'}
              </div>
            </div>
          </button>

          <button
            className={`phase-btn ${view === 'phase3' || view === 'defects' ? 'active' : ''} ${p3 ? 'done' : ''}`}
            onClick={() => setView('phase3')}
          >
            <div className="phase-num">3</div>
            <div>
              <div className="phase-title">Execution & Validation</div>
              <div className="phase-sub">
                {p3
                  ? `${p3.iterations_completed ?? 0} executed · ${p3.verdict_counts?.validated_defect ?? 0} defects`
                  : 'Run tests & validate defects'}
              </div>
            </div>
          </button>
        </nav>

        {/* Live Exploration / Execution Monitor (only visible while a job is running or failed) */}
        {activeJob && (isJobRunning || activeJob.status === 'failed') && (
          <section className="card">
            <div className="card-header">
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <MonitorPlay size={15} />
                <h2 className="card-title">Live Run: {activeJob.target_url || activeJob.run_id}</h2>
                <span className={`badge ${activeJob.status === 'failed' ? 'err' : 'info'}`}>
                  {activeJob.status} · {activeJob.current_stage}
                </span>
              </div>
              {isJobRunning && (
                <button className="btn btn-danger btn-sm" onClick={() => api.cancelJob(activeJob.job_id).then(setActiveJob)}>
                  <Square size={12} /> Stop
                </button>
              )}
            </div>
            <div className="card-body live-grid">
              <div className="live-viewport-box">
                {(activeJob.live_frame_seq || 0) > 0 ? (
                  <img
                    src={api.jobScreenshotUrl(activeJob.job_id, activeJob.live_frame_seq || 0)}
                    alt="Live browser preview"
                  />
                ) : (
                  <div style={{ color: '#94a3b8', fontSize: 13 }}>Starting Playwright browser…</div>
                )}
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div className="progress-track">
                  <div className="progress-fill" style={{ width: `${pct}%` }} />
                </div>
                <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                  <span className="badge">Actions: {lm.actions_attempted ?? 0}/{lm.max_actions ?? maxP1Actions}</span>
                  <span className="badge">Routes: {lm.routes_visited ?? 0}</span>
                  <span className="badge">Templates: {lm.templates ?? 0}</span>
                  <span className="badge">Controls: {lm.controls ?? 0}</span>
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
                {activeJob.error && <div className="banner-err">{activeJob.error}</div>}
              </div>
            </div>
          </section>
        )}

        {/* Active View Content */}
        {view === 'phase1' && <Phase1Page selectedRun={selectedRun} onContinuePhase2={handleContinuePhase2} />}

        {view === 'phase2' && (
          <Phase2Page
            selectedRun={selectedRun}
            onContinuePhase2={handleContinuePhase2}
            onRunSingleIntent={handleRunSingleIntent}
          />
        )}

        {view === 'phase3' && (
          <>
            <div style={{ display: 'flex', gap: 6 }}>
              <button
                className={`btn btn-sm ${phase3Tab === 'execution' ? 'btn-primary' : ''}`}
                onClick={() => setPhase3Tab('execution')}
              >
                Execution Timeline
              </button>
              <button
                className={`btn btn-sm ${phase3Tab === 'defects' ? 'btn-primary' : ''}`}
                onClick={() => setPhase3Tab('defects')}
              >
                Confirmed Defects & Neo4j Memory
              </button>
            </div>
            {phase3Tab === 'execution' ? (
              <Phase3Page selectedRun={selectedRun} onContinuePhase3={handleContinuePhase3} />
            ) : (
              <DefectCenterPage selectedRun={selectedRun} />
            )}
          </>
        )}

        {view === 'graph' && <KnowledgeGraphPage selectedRun={selectedRun} neo4j={neo4j} />}

        {view === 'kb' && <KnowledgeBasesPage kb={kb} />}

        {view === 'history' && (
          <RunHistoryPage
            runs={runs}
            selectedRunId={selectedRun?.run_id || null}
            onSelectRun={(rid) => {
              loadRun(rid)
              setShowLauncher(false)
              setView('phase1')
            }}
            onContinuePhase2={handleContinuePhase2}
          />
        )}
      </main>
    </>
  )
}
