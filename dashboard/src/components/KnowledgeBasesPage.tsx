import React, { useMemo, useState } from 'react'
import { BookOpen, Search } from 'lucide-react'
import type { KnowledgeBaseResponse } from '../types'

interface KnowledgeBasesPageProps {
  kb: KnowledgeBaseResponse | null
}

export function KnowledgeBasesPage({ kb }: KnowledgeBasesPageProps) {
  const [tab, setTab] = useState<'testing' | 'defect'>('testing')
  const [query, setQuery] = useState('')
  const [layerFilter, setLayerFilter] = useState('all')

  const entries = useMemo(() => {
    const list = tab === 'testing' ? kb?.testing_kb || [] : kb?.defect_kb || []
    const q = query.trim().toLowerCase()
    return list.filter((e: any) => {
      if (tab === 'defect' && layerFilter !== 'all' && e.defect_layer !== layerFilter) return false
      if (!q) return true
      return `${e.entry_id} ${e.title} ${e.category} ${e.testing_technique} ${e.principle_or_pattern} ${(e.testing_categories || []).join(' ')}`
        .toLowerCase()
        .includes(q)
    })
  }, [kb, tab, query, layerFilter])

  if (!kb) {
    return <div className="card"><div className="empty-state">Loading Dual-RAG Knowledge Bases from backend...</div></div>
  }

  return (
    <div className="card">
      <div className="card-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          <BookOpen size={15} />
          <h2 className="card-title">Dual-RAG Knowledge Bases</h2>
          <span className="badge info">{kb.testing_kb_count} Testing KB</span>
          <span className="badge warn">{kb.defect_kb_count} Historical Defect KB</span>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <div style={{ position: 'relative', width: 220 }}>
            <Search size={13} style={{ position: 'absolute', left: 9, top: 9, color: 'var(--text-muted)' }} />
            <input
              className="input"
              style={{ paddingLeft: 26, height: 30 }}
              placeholder="Search techniques, IDs..."
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          {tab === 'defect' && (
            <select
              className="select"
              style={{ width: 175, height: 30 }}
              value={layerFilter}
              onChange={(e) => setLayerFilter(e.target.value)}
            >
              <option value="all">All Defect Layers</option>
              <option value="general_pattern">General Pattern</option>
              <option value="historical_bug">Historical Bug</option>
              <option value="local_validated_memory">Validated Memory</option>
            </select>
          )}
        </div>
      </div>

      <div className="tab-bar">
        <button className={`tab-btn ${tab === 'testing' ? 'active' : ''}`} onClick={() => setTab('testing')}>
          Testing Knowledge Base ({kb.testing_kb_count})
        </button>
        <button className={`tab-btn ${tab === 'defect' ? 'active' : ''}`} onClick={() => setTab('defect')}>
          Historical Defect Knowledge Base ({kb.defect_kb_count})
        </button>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Entry ID</th>
              <th>Title & Technique</th>
              <th>22-Cat Mapping</th>
              <th>{tab === 'defect' ? 'Defect Layer' : 'Required Capabilities'}</th>
              <th>Expected Behavior / Principle</th>
            </tr>
          </thead>
          <tbody>
            {entries.map((e: any) => (
              <tr key={e.entry_id}>
                <td className="mono">{e.entry_id}</td>
                <td>
                  <div style={{ fontWeight: 500 }}>{e.title}</div>
                  <div style={{ fontSize: 11.5, color: 'var(--text-muted)' }}>{e.testing_technique}</div>
                </td>
                <td>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                    {(e.testing_categories || []).slice(0, 3).map((c: string) => (
                      <span key={c} className="badge">{c}</span>
                    ))}
                  </div>
                </td>
                <td>
                  {tab === 'defect' ? (
                    <span className={`badge ${e.defect_layer === 'historical_bug' ? 'warn' : e.defect_layer === 'local_validated_memory' ? 'err' : 'info'}`}>
                      {e.defect_layer}
                    </span>
                  ) : (
                    <span className="mono" style={{ fontSize: 11.5 }}>
                      {(e.required_capabilities || []).join(', ') || 'any'}
                    </span>
                  )}
                </td>
                <td style={{ maxWidth: 340, fontSize: 12 }}>{e.expected_behavior || e.principle_or_pattern}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
