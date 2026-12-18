import React from 'react'
import {
  BookOpen,
  Bug,
  Compass,
  GitBranch,
  History,
  LayoutDashboard,
  Moon,
  PlayCircle,
  Settings,
  Sparkles,
  Sun,
  type LucideIcon,
} from 'lucide-react'
import type { JobState, NavSection, Neo4jStatus, RunBundle, SavedRunSummary } from '../types'

interface TopNavProps {
  active: NavSection
  onSelect: (section: NavSection) => void
  theme: 'light' | 'dark'
  onToggleTheme: () => void
  neo4j: Neo4jStatus | null
  backendOnline: boolean
  runs: SavedRunSummary[]
  selectedRun: RunBundle | null
  activeJob: JobState | null
  onSelectRun: (runId: string) => void
}

const NAV_ITEMS: { id: NavSection; label: string; icon: LucideIcon }[] = [
  { id: 'overview', label: 'Workspace', icon: LayoutDashboard },
  { id: 'phase1', label: 'Phase 1 · Model', icon: Compass },
  { id: 'phase2', label: 'Phase 2 · Plan', icon: Sparkles },
  { id: 'phase3', label: 'Phase 3 · Execute', icon: PlayCircle },
  { id: 'defects', label: 'Defects', icon: Bug },
  { id: 'graph', label: 'Graph', icon: GitBranch },
  { id: 'kb', label: 'KB', icon: BookOpen },
  { id: 'history', label: 'Runs', icon: History },
]

export function TopNav({
  active,
  onSelect,
  theme,
  onToggleTheme,
  neo4j,
  backendOnline,
  runs,
  selectedRun,
  activeJob,
  onSelectRun,
}: TopNavProps) {
  const p1 = selectedRun?.phase1
  const p2 = selectedRun?.phase2
  const p3 = selectedRun?.phase3
  const isJobActive = Boolean(activeJob && ['queued', 'running', 'cancelling'].includes(activeJob.status))

  return (
    <>
      <header className="navbar">
        <div className="navbar-inner">
          <div className="brand-group" style={{ cursor: 'pointer' }} onClick={() => onSelect('overview')}>
            <div className="brand-mark">QA</div>
            <div>
              <div className="brand-name">QA-Engine</div>
            </div>
          </div>

          <nav className="nav-pills" aria-label="Primary navigation">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon
              return (
                <button
                  key={item.id}
                  className={`nav-pill ${active === item.id ? 'active' : ''}`}
                  onClick={() => onSelect(item.id)}
                >
                  <Icon size={14} />
                  <span>{item.label}</span>
                </button>
              )
            })}
          </nav>

          <div className="nav-right">
            {isJobActive && (
              <button className="badge info" style={{ cursor: 'pointer' }} onClick={() => onSelect('overview')}>
                <span className="live-dot-pulse" /> Live: {activeJob?.current_stage}
              </button>
            )}
            <span className="status-pill" title="FastAPI Backend">
              <span className={`status-dot ${backendOnline ? 'ok' : 'err'}`} />
              API
            </span>
            <span className="status-pill" title="Neo4j Knowledge Graph">
              <span className={`status-dot ${neo4j?.connected ? 'ok' : 'warn'}`} />
              Neo4j
            </span>
            <button
              className="btn btn-icon"
              onClick={onToggleTheme}
              title={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
            >
              {theme === 'light' ? <Moon size={15} /> : <Sun size={15} />}
            </button>
            <button
              className={`btn btn-icon ${active === 'settings' ? 'btn-primary' : ''}`}
              onClick={() => onSelect('settings')}
              title="Settings & System Health"
            >
              <Settings size={15} />
            </button>
          </div>
        </div>
      </header>

      {/* Contextual Run Switcher & 3-Phase Pipeline Stepper */}
      <div className="pipeline-strip">
        <div className="pipeline-strip-inner">
          <div className="run-context-left">
            <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-muted)' }}>ACTIVE RUN</span>
            <select
              className="select"
              style={{ width: 'auto', minWidth: 270, padding: '5px 10px', fontSize: 12.5 }}
              value={selectedRun?.run_id || ''}
              onChange={(e) => e.target.value && onSelectRun(e.target.value)}
            >
              {runs.length === 0 && <option value="">No runs yet — start one below</option>}
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} · {r.target_url.replace(/^https?:\/\//, '').slice(0, 38)} ({r.origin_kind === 'live_run' ? 'Live' : 'Saved'})
                </option>
              ))}
            </select>
            {p1 && (
              <>
                <span className="badge">{p1.architecture || 'web'}</span>
                <span className="badge info">{p1.mode || 'deterministic'}</span>
              </>
            )}
          </div>

          {selectedRun && (
            <div className="phase-stepper">
              <button
                className={`phase-step-btn ${active === 'phase1' ? 'current' : 'ready'}`}
                onClick={() => onSelect('phase1')}
              >
                <span>1. Model</span>
                <span className="mono" style={{ opacity: 0.9 }}>
                  {p1?.templates?.length ?? 0}t · {p1?.functionalities?.length ?? 0}f
                </span>
              </button>
              <span className="step-arrow">→</span>
              <button
                className={`phase-step-btn ${active === 'phase2' ? 'current' : p2 ? 'ready' : ''}`}
                onClick={() => onSelect('phase2')}
              >
                <span>2. Plan</span>
                <span className="mono" style={{ opacity: 0.9 }}>
                  {p2 ? `${p2.ranked_intents?.length ?? 0} intents` : 'pending'}
                </span>
              </button>
              <span className="step-arrow">→</span>
              <button
                className={`phase-step-btn ${active === 'phase3' ? 'current' : p3 ? 'ready' : ''}`}
                onClick={() => onSelect('phase3')}
              >
                <span>3. Execute</span>
                <span className="mono" style={{ opacity: 0.9 }}>
                  {p3 ? `${p3.iterations_completed ?? 0} runs` : 'pending'}
                </span>
              </button>
            </div>
          )}
        </div>
      </div>
    </>
  )
}
