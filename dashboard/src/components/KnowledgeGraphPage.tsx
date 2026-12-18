import React, { useEffect, useMemo, useState } from 'react'
import { GitBranch, Maximize2, Minimize2, RotateCcw, Search, ZoomIn, ZoomOut } from 'lucide-react'
import { api } from '../api'
import type { Neo4jStatus, RunBundle } from '../types'

interface KnowledgeGraphPageProps {
  selectedRun: RunBundle | null
  neo4j: Neo4jStatus | null
}

type Perspective = 'cross_phase' | 'navigation' | 'functionalities' | 'entities'

interface GNode {
  id: string
  label: string
  kind: string
  [k: string]: any
}
interface GEdge {
  source: string
  target: string
  type: string
  label?: string
}

const KIND_COLORS: Record<string, { fill: string; stroke: string }> = {
  ExplorationRunV5: { fill: '#eff6ff', stroke: '#2563eb' },
  PageTemplateV5: { fill: '#f0f9ff', stroke: '#0284c7' },
  BehavioralSubStateV5: { fill: '#f5f3ff', stroke: '#7c3aed' },
  FunctionalityV5: { fill: '#f0fdf4', stroke: '#16a34a' },
  DomainEntityV5: { fill: '#fffbeb', stroke: '#d97706' },
  TestPlanV5: { fill: '#ecfeff', stroke: '#0891b2' },
  TestIntentV5: { fill: '#fefce8', stroke: '#ca8a04' },
  ExecutionRecordV5: { fill: '#fef2f2', stroke: '#dc2626' },
}

export function KnowledgeGraphPage({ selectedRun, neo4j }: KnowledgeGraphPageProps) {
  const [graph, setGraph] = useState<{ nodes: GNode[]; edges: GEdge[] } | null>(null)
  const [perspective, setPerspective] = useState<Perspective>('cross_phase')
  const [search, setSearch] = useState('')
  const [maxNodes, setMaxNodes] = useState(36)
  const [zoom, setZoom] = useState(1)
  const [pan, setPan] = useState({ x: 0, y: 0 })
  const [dragging, setDragging] = useState<{ x: number; y: number } | null>(null)
  const [fullscreen, setFullscreen] = useState(false)
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!selectedRun) return
    setError(null)
    api
      .getRunGraph(selectedRun.run_id)
      .then((res) => {
        setGraph({ nodes: res.nodes || [], edges: res.edges || [] })
        setSelectedNodeId(null)
      })
      .catch((e) => setError(e?.message || 'Failed to load graph'))
  }, [selectedRun?.run_id])

  const filtered = useMemo(() => {
    if (!graph) return { nodes: [] as GNode[], edges: [] as GEdge[] }
    const allowedKinds: Record<Perspective, Set<string>> = {
      cross_phase: new Set([
        'ExplorationRunV5',
        'PageTemplateV5',
        'FunctionalityV5',
        'TestPlanV5',
        'TestIntentV5',
        'ExecutionRecordV5',
      ]),
      navigation: new Set(['ExplorationRunV5', 'PageTemplateV5', 'BehavioralSubStateV5']),
      functionalities: new Set(['ExplorationRunV5', 'FunctionalityV5', 'BehavioralSubStateV5', 'PageTemplateV5']),
      entities: new Set(['ExplorationRunV5', 'DomainEntityV5', 'FunctionalityV5', 'PageTemplateV5']),
    }
    const q = search.trim().toLowerCase()
    const nodes = graph.nodes
      .filter((n) => allowedKinds[perspective].has(n.kind))
      .filter((n) => !q || n.label.toLowerCase().includes(q) || n.kind.toLowerCase().includes(q))
      .slice(0, maxNodes)
    const idSet = new Set(nodes.map((n) => n.id))
    const edges = graph.edges.filter((e) => idSet.has(e.source) && idSet.has(e.target))
    return { nodes, edges }
  }, [graph, perspective, search, maxNodes])

  // Layered deterministic layout by node kind so graphs are immediately readable without physics jitter
  const layout = useMemo(() => {
    const kindOrder = [
      'ExplorationRunV5',
      'PageTemplateV5',
      'BehavioralSubStateV5',
      'FunctionalityV5',
      'DomainEntityV5',
      'TestPlanV5',
      'TestIntentV5',
      'ExecutionRecordV5',
    ]
    const buckets = new Map<string, GNode[]>()
    filtered.nodes.forEach((n) => {
      if (!buckets.has(n.kind)) buckets.set(n.kind, [])
      buckets.get(n.kind)!.push(n)
    })
    const activeLayers = kindOrder.filter((k) => (buckets.get(k)?.length || 0) > 0)
    const pos = new Map<string, { x: number; y: number }>()
    const colGap = 230
    const rowGap = 62
    activeLayers.forEach((kind, colIdx) => {
      const list = buckets.get(kind) || []
      list.forEach((n, rowIdx) => {
        pos.set(n.id, { x: 40 + colIdx * colGap, y: 40 + rowIdx * rowGap })
      })
    })
    return { pos, activeLayers }
  }, [filtered.nodes])

  const selectedNode = filtered.nodes.find((n) => n.id === selectedNodeId) || null
  const connectedEdges = useMemo(() => {
    if (!selectedNode) return []
    return filtered.edges.filter((e) => e.source === selectedNode.id || e.target === selectedNode.id)
  }, [selectedNode, filtered.edges])

  if (!selectedRun) {
    return (
      <div className="card">
        <div className="empty-state">Select a run to explore its interactive Knowledge Graph.</div>
      </div>
    )
  }

  return (
    <div className="card">
      <div className="card-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <GitBranch size={15} />
          <h2 className="card-title">Interactive Knowledge Graph</h2>
          <span className="badge mono">
            {filtered.nodes.length} nodes · {filtered.edges.length} edges
          </span>
          <span className={`badge ${neo4j?.connected ? 'ok' : ''}`}>
            Neo4j: {neo4j?.connected ? 'Live Connected' : 'JSON Projection'}
          </span>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <div style={{ position: 'relative', width: 190 }}>
            <Search size={13} style={{ position: 'absolute', left: 9, top: 9, color: 'var(--text-muted)' }} />
            <input
              className="input"
              style={{ paddingLeft: 26, height: 30 }}
              placeholder="Search nodes..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <label style={{ fontSize: 12, color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: 6 }}>
            Limit:
            <input
              type="range"
              min={12}
              max={80}
              value={maxNodes}
              onChange={(e) => setMaxNodes(Number(e.target.value))}
            />
            <span className="mono">{maxNodes}</span>
          </label>
        </div>
      </div>

      <div className="tab-bar">
        {[
          ['cross_phase', 'Cross-Phase Traceability (P1 → P2 → P3)'],
          ['navigation', 'Navigation & Behavioral States'],
          ['functionalities', 'Functionalities & Templates'],
          ['entities', 'Entities & Domain Structure'],
        ].map(([id, label]) => (
          <button
            key={id}
            className={`tab-btn ${perspective === id ? 'active' : ''}`}
            onClick={() => setPerspective(id as Perspective)}
          >
            {label}
          </button>
        ))}
      </div>

      <div className="card-body">
        {error && <div className="banner-err" style={{ marginBottom: 12 }}>{error}</div>}
        <div className="split-pane">
          <div
            className={`graph-wrap ${fullscreen ? 'fullscreen' : ''}`}
            onMouseDown={(e) => setDragging({ x: e.clientX - pan.x, y: e.clientY - pan.y })}
            onMouseMove={(e) => dragging && setPan({ x: e.clientX - dragging.x, y: e.clientY - dragging.y })}
            onMouseUp={() => setDragging(null)}
            onMouseLeave={() => setDragging(null)}
            style={{ cursor: dragging ? 'grabbing' : 'grab' }}
          >
            <div className="graph-toolbar">
              <button className="btn btn-sm" onClick={() => setZoom((z) => Math.min(2, +(z + 0.15).toFixed(2)))} title="Zoom in">
                <ZoomIn size={13} />
              </button>
              <button className="btn btn-sm" onClick={() => setZoom((z) => Math.max(0.4, +(z - 0.15).toFixed(2)))} title="Zoom out">
                <ZoomOut size={13} />
              </button>
              <button className="btn btn-sm" onClick={() => { setZoom(1); setPan({ x: 0, y: 0 }) }} title="Reset view">
                <RotateCcw size={13} />
              </button>
              <button className="btn btn-sm" onClick={() => setFullscreen((f) => !f)} title="Toggle fullscreen">
                {fullscreen ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
              </button>
            </div>

            <svg width="100%" height="100%">
              <g transform={`translate(${pan.x}, ${pan.y}) scale(${zoom})`}>
                {filtered.edges.map((e, i) => {
                  const p1 = layout.pos.get(e.source)
                  const p2 = layout.pos.get(e.target)
                  if (!p1 || !p2) return null
                  const isHi = selectedNodeId && (e.source === selectedNodeId || e.target === selectedNodeId)
                  return (
                    <line
                      key={i}
                      x1={p1.x + 170}
                      y1={p1.y + 20}
                      x2={p2.x}
                      y2={p2.y + 20}
                      stroke={isHi ? '#2563eb' : '#94a3b8'}
                      strokeWidth={isHi ? 2 : 1.1}
                      strokeOpacity={isHi ? 0.95 : 0.45}
                    />
                  )
                })}

                {filtered.nodes.map((n) => {
                  const p = layout.pos.get(n.id)
                  if (!p) return null
                  const sty = KIND_COLORS[n.kind] || { fill: '#f8fafc', stroke: '#64748b' }
                  const isSel = n.id === selectedNodeId
                  return (
                    <g
                      key={n.id}
                      transform={`translate(${p.x}, ${p.y})`}
                      onMouseDown={(ev) => ev.stopPropagation()}
                      onClick={(ev) => {
                        ev.stopPropagation()
                        setSelectedNodeId(n.id)
                      }}
                      style={{ cursor: 'pointer' }}
                    >
                      <rect
                        width={176}
                        height={40}
                        rx={6}
                        fill={sty.fill}
                        stroke={isSel ? '#0f172a' : sty.stroke}
                        strokeWidth={isSel ? 2.2 : 1.2}
                      />
                      <text x={8} y={14} fontSize={9.5} fill="#64748b" fontFamily="JetBrains Mono, monospace" style={{ pointerEvents: 'none', userSelect: 'none' }}>
                        {n.kind.replace('V5', '')}
                      </text>
                      <text x={8} y={30} fontSize={11.5} fontWeight={600} fill="#0f172a" style={{ pointerEvents: 'none', userSelect: 'none' }}>
                        {n.label.length > 22 ? `${n.label.slice(0, 21)}…` : n.label}
                      </text>
                    </g>
                  )
                })}
              </g>
            </svg>
          </div>

          <div className="card" style={{ boxShadow: 'none' }}>
            <div className="card-header">
              <h3 className="card-title">Node Inspector</h3>
            </div>
            <div className="card-body">
              {selectedNode ? (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
                  <div>
                    <span className="badge info">{selectedNode.kind}</span>
                    <h4 style={{ margin: '6px 0 4px', fontSize: 14 }}>{selectedNode.label}</h4>
                    <div className="mono" style={{ color: 'var(--text-muted)' }}>{selectedNode.id}</div>
                  </div>
                  <div className="kv-grid">
                    {Object.entries(selectedNode)
                      .filter(([k]) => !['id', 'label', 'kind'].includes(k))
                      .map(([k, v]) => (
                        <React.Fragment key={k}>
                          <div className="kv-key">{k}</div>
                          <div className="mono">{String(v)}</div>
                        </React.Fragment>
                      ))}
                  </div>
                  <div style={{ borderTop: '1px solid var(--border)', paddingTop: 10 }}>
                    <strong>Connected Relationships ({connectedEdges.length})</strong>
                    <div style={{ marginTop: 6, display: 'flex', flexDirection: 'column', gap: 4, maxHeight: 200, overflowY: 'auto' }}>
                      {connectedEdges.map((ce, idx) => (
                        <div key={idx} style={{ fontSize: 12 }}>
                          <span className="badge">{ce.type}</span>{' '}
                          <span className="mono">{ce.source === selectedNode.id ? `→ ${ce.target}` : `← ${ce.source}`}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="empty-state">
                  Click any node in the graph to inspect its metadata and cross-phase relationships. Drag canvas to pan.
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}
