import React from 'react'
import { Database, RefreshCw, Server } from 'lucide-react'
import type { HealthResponse, KnowledgeBaseResponse, Neo4jStatus } from '../types'

interface SettingsPageProps {
  health: HealthResponse | null
  neo4j: Neo4jStatus | null
  kb: KnowledgeBaseResponse | null
  theme: 'light' | 'dark'
  onToggleTheme: () => void
  onRefresh: () => void
}

export function SettingsPage({
  health,
  neo4j,
  kb,
  theme,
  onToggleTheme,
  onRefresh,
}: SettingsPageProps) {
  return (
    <div className="two-col">
      <div className="card">
        <div className="card-header">
          <h2 className="card-title">
            <Server size={15} /> Backend & Environment Status
          </h2>
          <button className="btn btn-sm" onClick={onRefresh}>
            <RefreshCw size={13} /> Refresh
          </button>
        </div>
        <div className="card-body" style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div>
            <strong>API Status:</strong>{' '}
            <span className={`badge ${health?.status === 'ok' ? 'ok' : 'err'}`}>
              {health?.status === 'ok' ? `Online (v${health.version})` : 'Offline'}
            </span>
          </div>
          <div>
            <strong>Graph Schema Version:</strong> <span className="mono">{health?.schema_version || '5.3.0'}</span>
          </div>
          <div>
            <strong>Active Background Jobs:</strong> {health?.active_jobs ?? 0}
          </div>
          <div>
            <strong>Indexed Runs:</strong> {health?.saved_runs_count ?? 0}
          </div>
          <div>
            <strong>Knowledge Bases Loaded:</strong>{' '}
            {kb ? `${kb.testing_kb_count} Testing KB · ${kb.defect_kb_count} Historical Defect KB` : 'Loading...'}
          </div>
          <div style={{ paddingTop: 10, borderTop: '1px solid var(--border)' }}>
            <strong>Appearance:</strong>{' '}
            <button className="btn btn-sm" onClick={onToggleTheme} style={{ marginLeft: 8 }}>
              Switch to {theme === 'light' ? 'Dark' : 'Light'} Mode
            </button>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h2 className="card-title">
            <Database size={15} /> Neo4j Persistence Health
          </h2>
          <span className={`badge ${neo4j?.connected ? 'ok' : ''}`}>
            {neo4j?.connected ? 'Connected' : 'Offline'}
          </span>
        </div>
        <div className="card-body">
          <div style={{ marginBottom: 10 }}>
            <strong>Database:</strong> <span className="mono">{neo4j?.database || 'neo4j'}</span>
          </div>
          {!neo4j?.connected && neo4j?.reason && (
            <div className="banner-err" style={{ marginBottom: 10 }}>
              {neo4j.reason}
            </div>
          )}
          {neo4j?.connected && Object.keys(neo4j.node_counts || {}).length > 0 ? (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Node Label</th>
                    <th>Count</th>
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(neo4j.node_counts).map(([lbl, cnt]) => (
                    <tr key={lbl}>
                      <td className="mono">{lbl}</td>
                      <td>{cnt}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div style={{ color: 'var(--text-muted)', fontSize: 12.5 }}>
              Start Neo4j with <code className="mono">docker compose -f docker-compose.neo4j.yml up -d</code> to enable
              live cross-phase persistence and cross-run defect memory.
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
