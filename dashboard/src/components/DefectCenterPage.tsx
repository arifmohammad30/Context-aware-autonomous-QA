import React, { useEffect, useState } from 'react'
import { Bug, Database, ShieldAlert } from 'lucide-react'
import { api } from '../api'
import type { RunBundle } from '../types'

interface DefectCenterPageProps {
  selectedRun: RunBundle | null
}

export function DefectCenterPage({ selectedRun }: DefectCenterPageProps) {
  const [neoDefects, setNeoDefects] = useState<Record<string, any>[]>([])
  const [neoConnected, setNeoConnected] = useState<boolean | null>(null)

  useEffect(() => {
    setNeoConnected(null)
    api
      .neo4jDefects()
      .then((res) => {
        setNeoConnected(Boolean(res.connected))
        setNeoDefects(res.defects || [])
      })
      .catch(() => setNeoConnected(false))
  }, [selectedRun?.run_id])

  const p3Records: any[] = selectedRun?.phase3?.records || []
  const currentDefects = p3Records.filter((r) => r.verdict === 'validated_defect' || r.verdict === 'potential_defect')
  const validatedCount = currentDefects.filter((r) => r.verdict === 'validated_defect').length
  const potentialCount = currentDefects.filter((r) => r.verdict === 'potential_defect').length

  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Current Run Validated (2/2)</div>
          <div className="kpi-value" style={{ color: 'var(--err)' }}>{validatedCount}</div>
          <div className="kpi-sub">Confirmed reproducible defects</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Current Run Potential (1/2)</div>
          <div className="kpi-value" style={{ color: 'var(--warn)' }}>{potentialCount}</div>
          <div className="kpi-sub">Unconfirmed or server-state-caveated</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Cross-Run Neo4j Memory</div>
          <div className="kpi-value">{neoConnected === null ? '…' : neoDefects.length}</div>
          <div className="kpi-sub">
            {neoConnected === null
              ? 'Loading Neo4j defect memory…'
              : neoConnected
                ? 'Live from Neo4j ValidatedDefectV5'
                : 'Neo4j offline'}
          </div>
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h2 className="card-title"><Bug size={15} /> Current Run Findings ({currentDefects.length})</h2>
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            Inconclusive and execution_failed runs are strictly excluded
          </span>
        </div>
        <div className="card-body">
          {currentDefects.length === 0 ? (
            <div className="empty-state">
              No validated or potential defects recorded in the currently selected run.
            </div>
          ) : (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {currentDefects.map((d) => (
                <div
                  key={d.record_id}
                  style={{
                    border: `1px solid ${d.verdict === 'validated_defect' ? 'var(--err-border)' : 'var(--warn-border)'}`,
                    borderRadius: 8,
                    padding: 14,
                  }}
                >
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10 }}>
                    <strong>{d.title}</strong>
                    <span className={`badge ${d.verdict === 'validated_defect' ? 'err' : 'warn'}`}>
                      <ShieldAlert size={12} /> {d.verdict} {d.confirmation?.reproduced ? '(2/2)' : '(1/2)'}
                    </span>
                  </div>
                  <div className="mono" style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4 }}>
                    {d.functionality_name} · {d.observation?.target_route} · {d.testing_category}
                  </div>
                  <div style={{ marginTop: 8, fontSize: 13 }}>{d.oracle_reason}</div>
                  {d.confirmation?.fault_signature && (
                    <div className="mono" style={{ marginTop: 6, fontSize: 11.5 }}>
                      Fault signature: {d.confirmation.fault_signature}
                    </div>
                  )}
                  {d.confirmation?.attribution_summary && (
                    <div style={{ marginTop: 4, fontSize: 12, color: 'var(--text-secondary)' }}>
                      {d.confirmation.attribution_summary}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="card">
        <div className="card-header">
          <h2 className="card-title"><Database size={15} /> Cross-Run Validated Defect Memory (Neo4j)</h2>
          <span className={`badge ${neoConnected ? 'ok' : ''}`}>
            {neoConnected === null ? 'Loading…' : neoConnected ? 'Connected' : 'Offline'}
          </span>
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Application Origin</th>
                <th>Functionality / Route</th>
                <th>Fault Signature</th>
                <th>Run ID</th>
              </tr>
            </thead>
            <tbody>
              {neoDefects.length === 0 ? (
                <tr>
                  <td colSpan={4} className="empty-state">
                    {neoConnected === null
                      ? 'Querying Neo4j ValidatedDefectV5 records…'
                      : neoConnected
                        ? 'No cross-run validated defects stored in Neo4j yet.'
                        : 'Start Neo4j to inspect cross-run defect memory.'}
                  </td>
                </tr>
              ) : (
                neoDefects.map((vd, i) => (
                  <tr key={vd.defect_key || i}>
                    <td className="mono">{vd.origin}</td>
                    <td className="mono">{vd.functionality_name} · {vd.route}</td>
                    <td className="mono">{vd.fault_signature}</td>
                    <td className="mono">{vd.latest_run_id}</td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </>
  )
}
