import React, { useState } from 'react'
import { ChevronDown, ChevronUp, Play, Square, Terminal } from 'lucide-react'
import type { JobCreateRequest, JobState, SavedRunSummary, WorkflowMode } from '../types'

interface LauncherCardProps {
  runs: SavedRunSummary[]
  activeJob: JobState | null
  onLaunch: (req: JobCreateRequest) => Promise<void>
  onCancel: (jobId: string) => Promise<void>
  onOpenRun: (runId: string) => void
  launching: boolean
}

const PRESETS: { id: WorkflowMode; label: string; hint: string }[] = [
  { id: 'phase1_only', label: 'Phase 1: Application Modeling', hint: 'Explore URL & build 16-category model' },
  { id: 'phase1_and_2', label: 'Phase 1 + 2: Model & Plan', hint: 'Explore URL & prioritize Dual-RAG intents' },
  { id: 'full_closed_loop', label: 'Full Autonomous (Phases 1–3)', hint: 'Model, plan, execute, confirm & adapt' },
  { id: 'phase2_from_saved', label: 'Plan from Saved Model', hint: 'Skip Phase 1 using a saved run' },
  { id: 'phase3_from_saved', label: 'Execute from Saved Model', hint: 'Run Phase 2+3 on a saved run' },
]

export function LauncherCard({
  runs,
  activeJob,
  onLaunch,
  onCancel,
  onOpenRun,
  launching,
}: LauncherCardProps) {
  const [workflowMode, setWorkflowMode] = useState<WorkflowMode>('phase1_and_2')
  const [targetUrl, setTargetUrl] = useState('https://demo.playwright.dev/todomvc/#/')
  const [savedRunId, setSavedRunId] = useState(runs[0]?.run_id || '')
  const [mode, setMode] = useState<'deterministic' | 'hybrid'>('deterministic')
  const [strategy, setStrategy] = useState<'adaptive' | 'risk_only' | 'coverage_only' | 'random'>('adaptive')
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [maxP1Actions, setMaxP1Actions] = useState(30)
  const [maxP1Duration, setMaxP1Duration] = useState(60)
  const [maxP3Iterations, setMaxP3Iterations] = useState(4)
  const [maxP3Duration, setMaxP3Duration] = useState(90)
  const [persistNeo4j, setPersistNeo4j] = useState(false)
  const [useHistoricalMemory, setUseHistoricalMemory] = useState(false)
  const [allowActiveSecurity, setAllowActiveSecurity] = useState(false)
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  const usesSavedModel = workflowMode === 'phase2_from_saved' || workflowMode === 'phase3_from_saved'
  const isRunning = activeJob && ['queued', 'running', 'cancelling'].includes(activeJob.status)

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setFormError(null)
    if (!usesSavedModel && !targetUrl.trim().startsWith('http')) {
      setFormError('Please enter a valid http:// or https:// target URL.')
      return
    }
    const chosenSaved = savedRunId || runs[0]?.run_id
    if (usesSavedModel && !chosenSaved) {
      setFormError('No saved Phase 1 model available to continue from.')
      return
    }
    try {
      await onLaunch({
        workflow_mode: workflowMode,
        target_url: usesSavedModel ? undefined : targetUrl.trim(),
        saved_run_id: usesSavedModel ? chosenSaved : undefined,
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
        headless: true,
      })
      setPassword('') // Clear password from UI state immediately after launch
    } catch (err: any) {
      setFormError(err?.message || 'Failed to launch job')
    }
  }

  return (
    <div className="card">
      <div className="card-header">
        <h2 className="card-title">
          <Play size={15} /> Autonomous Testing Launcher
        </h2>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => setShowAdvanced((v) => !v)}
        >
          {showAdvanced ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
          <span>{showAdvanced ? 'Hide Advanced' : 'Advanced Settings'}</span>
        </button>
      </div>

      <div className="card-body">
        <div className="preset-row" role="group" aria-label="Workflow presets">
          {PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              className={`preset-btn ${workflowMode === p.id ? 'active' : ''}`}
              onClick={() => setWorkflowMode(p.id)}
              title={p.hint}
            >
              {p.label}
            </button>
          ))}
        </div>

        <form onSubmit={handleSubmit}>
          <div className="form-grid" style={{ alignItems: 'end' }}>
            {!usesSavedModel ? (
              <div className="field" style={{ gridColumn: 'span 2' }}>
                <label htmlFor="target-url">Target Application URL</label>
                <input
                  id="target-url"
                  className="input mono"
                  type="url"
                  placeholder="https://example.com"
                  value={targetUrl}
                  onChange={(e) => setTargetUrl(e.target.value)}
                  required
                />
              </div>
            ) : (
              <div className="field" style={{ gridColumn: 'span 2' }}>
                <label htmlFor="saved-run-select">Saved Application Model</label>
                <select
                  id="saved-run-select"
                  className="select mono"
                  value={savedRunId || runs[0]?.run_id || ''}
                  onChange={(e) => setSavedRunId(e.target.value)}
                >
                  {runs.map((r) => (
                    <option key={r.run_id} value={r.run_id}>
                      {r.run_id} — {r.target_url} ({r.origin_kind === 'live_run' ? 'Live' : 'Saved Research'})
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div className="field">
              <label htmlFor="exec-mode">Operating Mode</label>
              <select
                id="exec-mode"
                className="select"
                value={mode}
                onChange={(e) => setMode(e.target.value as 'deterministic' | 'hybrid')}
              >
                <option value="deterministic">Deterministic (No LLM)</option>
                <option value="hybrid">Hybrid (Deterministic + LLM)</option>
              </select>
            </div>

            <div className="field" style={{ display: 'flex', gap: 8 }}>
              <button
                type="submit"
                className="btn btn-primary"
                disabled={Boolean(launching || isRunning)}
                style={{ flex: 1 }}
              >
                <Play size={14} />
                <span>{launching ? 'Starting...' : isRunning ? 'Running...' : 'Start Run'}</span>
              </button>
              {isRunning && activeJob && (
                <button
                  type="button"
                  className="btn btn-danger"
                  onClick={() => onCancel(activeJob.job_id)}
                  disabled={activeJob.status === 'cancelling'}
                >
                  <Square size={13} />
                  <span>{activeJob.status === 'cancelling' ? 'Stopping...' : 'Cancel'}</span>
                </button>
              )}
            </div>
          </div>

          {showAdvanced && (
            <div
              style={{
                marginTop: 14,
                paddingTop: 14,
                borderTop: '1px solid var(--border)',
                display: 'flex',
                flexDirection: 'column',
                gap: 12,
              }}
            >
              <div className="form-grid">
                <div className="field">
                  <label htmlFor="strategy-sel">Prioritization Strategy</label>
                  <select
                    id="strategy-sel"
                    className="select"
                    value={strategy}
                    onChange={(e) => setStrategy(e.target.value as any)}
                  >
                    <option value="adaptive">Adaptive (10-Factor)</option>
                    <option value="risk_only">Risk Only</option>
                    <option value="coverage_only">Coverage Only</option>
                    <option value="random">Random Baseline</option>
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="auth-user">Test Username / Email (Optional)</label>
                  <input
                    id="auth-user"
                    className="input"
                    type="text"
                    placeholder="standard_user"
                    value={username}
                    onChange={(e) => setUsername(e.target.value)}
                    autoComplete="off"
                  />
                </div>
                <div className="field">
                  <label htmlFor="auth-pass">Test Password (Never Saved)</label>
                  <input
                    id="auth-pass"
                    className="input"
                    type="password"
                    placeholder="••••••••"
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    autoComplete="new-password"
                  />
                </div>
              </div>

              <div className="form-grid">
                <div className="field">
                  <label htmlFor="p1-acts">Phase 1 Max Actions</label>
                  <input
                    id="p1-acts"
                    className="input"
                    type="number"
                    min={5}
                    max={250}
                    value={maxP1Actions}
                    onChange={(e) => setMaxP1Actions(Number(e.target.value))}
                  />
                </div>
                <div className="field">
                  <label htmlFor="p1-dur">Phase 1 Max Duration (s)</label>
                  <input
                    id="p1-dur"
                    className="input"
                    type="number"
                    min={10}
                    max={300}
                    value={maxP1Duration}
                    onChange={(e) => setMaxP1Duration(Number(e.target.value))}
                  />
                </div>
                <div className="field">
                  <label htmlFor="p3-iters">Phase 3 Max Iterations</label>
                  <input
                    id="p3-iters"
                    className="input"
                    type="number"
                    min={1}
                    max={50}
                    value={maxP3Iterations}
                    onChange={(e) => setMaxP3Iterations(Number(e.target.value))}
                  />
                </div>
                <div className="field">
                  <label htmlFor="p3-dur">Phase 3 Max Duration (s)</label>
                  <input
                    id="p3-dur"
                    className="input"
                    type="number"
                    min={15}
                    max={300}
                    value={maxP3Duration}
                    onChange={(e) => setMaxP3Duration(Number(e.target.value))}
                  />
                </div>
              </div>

              <div style={{ display: 'flex', flexWrap: 'wrap', gap: 18 }}>
                <label className="check-row">
                  <input type="checkbox" checked={persistNeo4j} onChange={(e) => setPersistNeo4j(e.target.checked)} />
                  Persist cross-phase graph to Neo4j
                </label>
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={useHistoricalMemory}
                    onChange={(e) => setUseHistoricalMemory(e.target.checked)}
                  />
                  Hydrate cross-run validated defect memory
                </label>
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={allowActiveSecurity}
                    onChange={(e) => setAllowActiveSecurity(e.target.checked)}
                  />
                  Authorize active security probes
                </label>
              </div>
            </div>
          )}
        </form>

        {formError && (
          <div className="banner-err" style={{ marginTop: 12 }}>
            {formError}
          </div>
        )}

        {activeJob && (
          <div style={{ marginTop: 16, paddingTop: 14, borderTop: '1px solid var(--border)' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Terminal size={14} />
                <span className="mono">{activeJob.job_id}</span>
                <span
                  className={`badge ${
                    activeJob.status === 'completed'
                      ? 'ok'
                      : activeJob.status === 'failed'
                        ? 'err'
                        : activeJob.status === 'cancelled'
                          ? 'warn'
                          : 'info'
                  }`}
                >
                  {activeJob.status} · {activeJob.current_stage}
                </span>
                {activeJob.elapsed_seconds > 0 && (
                  <span style={{ color: 'var(--text-muted)', fontSize: 12 }}>
                    {activeJob.elapsed_seconds.toFixed(1)}s
                  </span>
                )}
              </div>
              {activeJob.run_id && (
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => onOpenRun(activeJob.run_id!)}
                >
                  Inspect Run {activeJob.run_id}
                </button>
              )}
            </div>
            <div className="log-box" aria-label="Live stage activity log">
              {activeJob.stage_logs.map((entry, idx) => (
                <div key={idx} className="log-line">
                  <span className="mono" style={{ color: 'var(--text-muted)', flexShrink: 0 }}>
                    {entry.timestamp.slice(11, 19)}
                  </span>
                  <span className="badge" style={{ flexShrink: 0 }}>
                    {entry.stage}
                  </span>
                  <span>{entry.message}</span>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  )
}
