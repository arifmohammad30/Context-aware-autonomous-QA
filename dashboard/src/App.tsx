import React, { useCallback, useEffect, useState } from 'react'
import { api } from './api'
import { DefectCenterPage } from './components/DefectCenterPage'
import { KnowledgeBasesPage } from './components/KnowledgeBasesPage'
import { KnowledgeGraphPage } from './components/KnowledgeGraphPage'
import { OverviewPage } from './components/OverviewPage'
import { Phase1Page } from './components/Phase1Page'
import { Phase2Page } from './components/Phase2Page'
import { Phase3Page } from './components/Phase3Page'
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
        // Prefer a run that already has Phase 2/3 data so all tabs show rich real evidence immediately
        const richest = rList.find((r) => r.has_phase3 && r.has_phase2) || rList.find((r) => r.has_phase2) || rList[0]
        await loadRun(richest.run_id)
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

  async function handleContinuePhase3(runId: string) {
    setActiveNav('overview')
    await handleLaunch({
      workflow_mode: 'phase3_from_saved',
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

  async function handleRunSingleIntent(runId: string, intentId: string) {
    setActiveNav('overview')
    await handleLaunch({
      workflow_mode: 'single_intent',
      saved_run_id: runId,
      intent_id: intentId,
      mode: 'deterministic',
      strategy: 'adaptive',
      max_p1_actions: 30,
      max_p1_duration: 60,
      max_p3_iterations: 1,
      max_p3_duration: 60,
      allow_active_security: false,
      persist_neo4j: false,
      use_historical_memory: false,
      headless: true,
    })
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
              <span className="badge info">Job running: {activeJob.current_stage}</span>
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

          {activeNav === 'phase1' && (
            <Phase1Page selectedRun={selectedRun} onContinuePhase2={handleContinuePhase2} />
          )}

          {activeNav === 'phase2' && (
            <Phase2Page
              selectedRun={selectedRun}
              onContinuePhase2={handleContinuePhase2}
              onRunSingleIntent={handleRunSingleIntent}
            />
          )}

          {activeNav === 'phase3' && (
            <Phase3Page selectedRun={selectedRun} onContinuePhase3={handleContinuePhase3} />
          )}

          {activeNav === 'defects' && <DefectCenterPage selectedRun={selectedRun} />}

          {activeNav === 'graph' && <KnowledgeGraphPage selectedRun={selectedRun} neo4j={neo4j} />}

          {activeNav === 'kb' && <KnowledgeBasesPage kb={kb} />}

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
        </main>
      </div>
    </div>
  )
}
