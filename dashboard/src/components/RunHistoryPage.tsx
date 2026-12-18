import React, { useMemo, useState } from 'react'
import { History, Play, Search } from 'lucide-react'
import type { SavedRunSummary } from '../types'

interface RunHistoryPageProps {
  runs: SavedRunSummary[]
  selectedRunId: string | null
  onSelectRun: (runId: string) => void
  onContinuePhase2: (runId: string) => void
}

export function RunHistoryPage({
  runs,
  selectedRunId,
  onSelectRun,
  onContinuePhase2,
}: RunHistoryPageProps) {
  const [query, setQuery] = useState('')
  const [originFilter, setOriginFilter] = useState<'all' | 'live_run' | 'saved_research_run'>('all')

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return runs.filter((r) => {
      if (originFilter !== 'all' && r.origin_kind !== originFilter) return false
      if (!q) return true
      return (
        r.run_id.toLowerCase().includes(q) ||
        r.target_url.toLowerCase().includes(q) ||
        r.architecture.toLowerCase().includes(q) ||
        r.domain.toLowerCase().includes(q)
      )
    })
  }, [runs, query, originFilter])

  return (
    <div className="card">
      <div className="card-header">
        <h2 className="card-title">
          <History size={15} /> Run History ({filtered.length})
        </h2>
        <div style={{ display: 'flex', gap: 8 }}>
          <div style={{ position: 'relative', width: 240 }}>
            <Search size={14} style={{ position: 'absolute', left: 9, top: 10, color: 'var(--text-muted)' }} />
            <input
              className="input"
              style={{ paddingLeft: 28 }}
              placeholder="Search URL, run ID, arch..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <select
            className="select"
            style={{ width: 170 }}
            value={originFilter}
            onChange={(e) => setOriginFilter(e.target.value as any)}
          >
            <option value="all">All Origins</option>
            <option value="live_run">Live Runs Only</option>
            <option value="saved_research_run">Saved Research Only</option>
          </select>
        </div>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Run ID</th>
              <th>Target URL</th>
              <th>Origin</th>
              <th>Arch / Mode</th>
              <th>Phase 1</th>
              <th>Phase 2</th>
              <th>Phase 3</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {filtered.map((r) => (
              <tr key={r.run_id} style={r.run_id === selectedRunId ? { background: 'var(--accent-soft)' } : undefined}>
                <td className="mono">{r.run_id}</td>
                <td className="mono">{r.target_url}</td>
                <td>
                  <span className={`badge ${r.origin_kind === 'live_run' ? 'ok' : 'info'}`}>
                    {r.origin_kind === 'live_run' ? 'Live Run' : 'Saved Research'}
                  </span>
                </td>
                <td>
                  {r.architecture} · {r.mode}
                </td>
                <td>
                  {r.routes_visited}/{r.routes_discovered} routes · {r.functionalities_count} funcs
                </td>
                <td>{r.has_phase2 ? `${r.feasible_intents} intents (${r.assertive_intents} assertive)` : '—'}</td>
                <td>
                  {r.has_phase3
                    ? Object.entries(r.verdict_counts)
                        .map(([k, v]) => `${k}:${v}`)
                        .join(', ')
                    : '—'}
                </td>
                <td style={{ display: 'flex', gap: 6 }}>
                  <button className="btn btn-sm" onClick={() => onSelectRun(r.run_id)}>
                    Inspect
                  </button>
                  {!r.has_phase2 && (
                    <button className="btn btn-sm btn-primary" onClick={() => onContinuePhase2(r.run_id)}>
                      <Play size={12} /> Plan P2
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
