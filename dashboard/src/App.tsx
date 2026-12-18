import React, { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import { OverviewPage } from './components/OverviewPage'
import { RunHistoryPage } from './components/RunHistoryPage'
import { SettingsPage } from './components/SettingsPage'
import { Sidebar } from './components/Sidebar'
import type {
  HealthResponse,
  JobCreateRequest,
  JobState,
  KnowledgeBaseResponse,
  NavSection,
  Neo4jStatus,
  RunBundle,
  SavedRunSummary,
} from './types'

const SECTION_TITLES: Record<NavSection, string> = {
  overview: 'Overview',
  phase1: 'Application Understanding — Phase 1',
  phase2: 'Testing Intelligence — Phase 2',
  phase3: 'Execution & Validation — Phase 3',
  defects: 'Defect Center',
  graph: 'Knowledge Graph',
  kb: 'Knowledge Bases',
  history: 'Run History',
  settings: 'Settings & System Health',
}

export default function App() {
  const [activeNav, setActiveNav] = useState<NavSection>('overview')
  const [collapsed, setCollapsed] = useState(false)
  const [theme, setTheme] = useState<'light' | 'dark'>('light')

  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [neo4j, setNeo4j] = useState<Neo4jStatus | null>(null)
  const [kb, setKb] = useState<KnowledgeBaseResponse | null>(null)
  const [runs, setRuns] = useState<SavedRunSummary[]>([])
  const [selectedRun, setSelectedRun] = useState<RunBundle | null>(null)
  const [activeJob, setActiveJob] = useState<JobState | null>(null)
  const [launching, setLaunching] = useState(false)
  const [globalError, setGlobalError] = useState<string | null>(null)

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
  }, [theme])

  const loadRun = useCallback(async (runId: string) => {
    try {
      const bundle = await api.getRun(runId)
      setSelectedRun(bundle)
      setGlobalError(null)
    } catch (err: any) {
      setGlobalError(`Failed to load run ${runId}: ${err?.message || 'error'}`)
    }
  }, [])

  const refreshAll = useCallback(async () => {
    try {
      const [h, n, rList, kbData] = await Promise.all([
        api.health(),
        api.neo4jStatus(),
        api.listRuns(),
        api.getKnowledgeBases(),
      ])
      setHealth(h)
      setNeo4j(n)
      setRuns(rList)
      setKb(kbData)
      setGlobalError(null)
      if (!selectedRun && rList.length > 0) {
        await loadRun(rList[0].run_id)
      }
    } catch (err: any) {
      setHealth(null)
      setGlobalError(`Backend API unreachable (${err?.message || 'connection refused'}). Start FastAPI on port 8000.`)
    }
  }, [selectedRun, loadRun])

  useEffect(() => {
    refreshAll()
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  // Poll active running job
  useEffect(() => {
    if (!activeJob || !['queued', 'running', 'cancelling'].includes(activeJob.status)) {
      return
    }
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
    }, 1000)
    return () => window.clearInterval(timer)
  }, [activeJob, loadRun])

  async function handleLaunch(req: JobCreateRequest) {
    setLaunching(true)
    try {
      const job = await api.createJob(req)
      setActiveJob(job)
    } finally {
      setLaunching(false)
    }
  }

  async function handleCancel(jobId: string) {
    const job = await api.cancelJob(jobId)
    setActiveJob(job)
  }

  async function handleContinuePhase2(runId: string) {
    setActiveNav('overview')
    await handleLaunch({
      workflow_mode: 'phase2_from_saved',
      saved_run_id: runId,
      mode: 'deterministic',
      strategy: 'adaptive',
      max_p1_actions: 30,
      max_p1_duration: 60,
      max_p3_iterations: 4,
      max_p3_duration: 90,
      allow_active_security: false,
      persist_neo4j: false,
      use_historical_memory: false,
      headless: true,
    })
  }

  function renderBatchPlaceholder(title: string, batchLabel: string, liveSummary: string) {
    return (
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">{title}</h2>
          <span className="badge info">Scheduled for {batchLabel}</span>
        </div>
        <div className="card-body">
          <p style={{ marginTop: 0, color: 'var(--text-secondary)' }}>{liveSummary}</p>
          <p style={{ marginBottom: 0, fontSize: 12.5, color: 'var(--text-muted)' }}>
            UI Batch 1 establishes the backend API, background job lifecycle, saved-run catalog, Neo4j health
            integration, design system, and Overview/Launcher workflow. Dedicated deep-dive visualizers for this view
            will be implemented in {batchLabel}.
          </p>
        </div>
      </div>
    )
  }

  return (
    <div className="app-shell">
      <Sidebar
        active={activeNav}
        onSelect={setActiveNav}
        collapsed={collapsed}
        onToggleCollapse={() => setCollapsed((c) => !c)}
        theme={theme}
        onToggleTheme={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
        neo4j={neo4j}
        backendOnline={health?.status === 'ok'}
      />

      <div className="main-col">
        <header className="topbar">
          <div className="topbar-title">
            <span>{SECTION_TITLES[activeNav]}</span>
            {selectedRun && (
              <span className="badge mono" style={{ fontWeight: 500 }}>
                {selectedRun.run_id}
              </span>
            )}
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            {activeJob && ['queued', 'running', 'cancelling'].includes(activeJob.status) && (
              <span className="badge info">
                Job running: {activeJob.current_stage}
              </span>
            )}
            <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>QA-Engine v5.3.0</span>
          </div>
        </header>

        <main className="content">
          {globalError && <div className="banner-err">{globalError}</div>}

          {activeNav === 'overview' && (
            <OverviewPage
              runs={runs}
              selectedRun={selectedRun}
              activeJob={activeJob}
              neo4j={neo4j}
              launching={launching}
              onLaunch={handleLaunch}
              onCancel={handleCancel}
              onSelectRun={loadRun}
              onNavigate={setActiveNav}
            />
          )}

          {activeNav === 'history' && (
            <RunHistoryPage
              runs={runs}
              selectedRunId={selectedRun?.run_id || null}
              onSelectRun={(rid) => {
                loadRun(rid)
                setActiveNav('overview')
              }}
              onContinuePhase2={handleContinuePhase2}
            />
          )}

          {activeNav === 'settings' && (
            <SettingsPage
              health={health}
              neo4j={neo4j}
              kb={kb}
              theme={theme}
              onToggleTheme={() => setTheme((t) => (t === 'light' ? 'dark' : 'light'))}
              onRefresh={refreshAll}
            />
          )}

          {activeNav === 'phase1' &&
            renderBatchPlaceholder(
              'Application Understanding — Phase 1',
              'UI Batch 2',
              selectedRun
                ? `Loaded Phase 1 model ${selectedRun.run_id} (${selectedRun.phase1?.templates?.length ?? 0} templates, ${selectedRun.phase1?.functionalities?.length ?? 0} functionalities, ${selectedRun.phase1?.controls?.length ?? 0} controls, ${selectedRun.phase1?.entities?.length ?? 0} entities).`
                : 'Select or launch a run to inspect its 16-category application model.',
            )}

          {activeNav === 'phase2' &&
            renderBatchPlaceholder(
              'Testing Intelligence — Phase 2',
              'UI Batch 2',
              selectedRun?.phase2
                ? `Loaded Phase 2 plan ${selectedRun.phase2.plan_id} (${selectedRun.phase2.ranked_intents?.length ?? 0} ranked intents, strategy=${selectedRun.phase2.strategy}).`
                : 'No Phase 2 plan generated for the selected run yet. Launch Phase 2 from Overview or Run History.',
            )}

          {activeNav === 'phase3' &&
            renderBatchPlaceholder(
              'Execution & Validation — Phase 3',
              'UI Batch 3',
              selectedRun?.phase3
                ? `Loaded Phase 3 closed-loop report ${selectedRun.phase3.report_id} (${selectedRun.phase3.iterations_completed} iterations).`
                : 'No Phase 3 execution report for the selected run yet.',
            )}

          {activeNav === 'defects' &&
            renderBatchPlaceholder(
              'Defect Center',
              'UI Batch 3',
              'Displays confirmed 2/2 validated defects and potential defects with fault signatures, attribution, and reproduction steps.',
            )}

          {activeNav === 'graph' &&
            renderBatchPlaceholder(
              'Interactive Knowledge Graph',
              'UI Batch 2',
              `Backend graph projection endpoint (/api/v5/runs/{run_id}/graph) and Neo4j live status (${neo4j?.connected ? 'Connected' : 'Offline'}) are active and ready for the interactive graph viewer.`,
            )}

          {activeNav === 'kb' &&
            renderBatchPlaceholder(
              'Knowledge Bases (Dual-RAG)',
              'UI Batch 3',
              kb
                ? `Connected to live backend KB endpoint: ${kb.testing_kb_count} Testing KB methodologies and ${kb.defect_kb_count} Historical Defect KB entries loaded.`
                : 'Loading live Knowledge Base counts from backend...',
            )}
        </main>
      </div>
    </div>
  )
}
