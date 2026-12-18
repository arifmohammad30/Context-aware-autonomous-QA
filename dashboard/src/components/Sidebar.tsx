import React from 'react'
import {
  Activity,
  BookOpen,
  Bug,
  ChevronLeft,
  ChevronRight,
  Compass,
  GitBranch,
  History,
  type LucideIcon,
  LayoutDashboard,
  Moon,
  PlayCircle,
  Settings,
  Sparkles,
  Sun,
} from 'lucide-react'
import type { NavSection, Neo4jStatus } from '../types'

interface SidebarProps {
  active: NavSection
  onSelect: (s: NavSection) => void
  collapsed: boolean
  onToggleCollapse: () => void
  theme: 'light' | 'dark'
  onToggleTheme: () => void
  neo4j: Neo4jStatus | null
  backendOnline: boolean
}

const NAV_ITEMS: { id: NavSection; label: string; icon: LucideIcon }[] = [
  { id: 'overview', label: 'Overview', icon: LayoutDashboard },
  { id: 'phase1', label: 'Phase 1: Application', icon: Compass },
  { id: 'phase2', label: 'Phase 2: Intelligence', icon: Sparkles },
  { id: 'phase3', label: 'Phase 3: Execution', icon: PlayCircle },
  { id: 'defects', label: 'Defect Center', icon: Bug },
  { id: 'graph', label: 'Knowledge Graph', icon: GitBranch },
  { id: 'kb', label: 'Knowledge Bases', icon: BookOpen },
  { id: 'history', label: 'Run History', icon: History },
  { id: 'settings', label: 'Settings', icon: Settings },
]

export function Sidebar({
  active,
  onSelect,
  collapsed,
  onToggleCollapse,
  theme,
  onToggleTheme,
  neo4j,
  backendOnline,
}: SidebarProps) {
  return (
    <aside className={`sidebar ${collapsed ? 'collapsed' : ''}`}>
      <div className="sidebar-header">
        <div className="brand">
          <span className="brand-mark">QA</span>
          {!collapsed && <span>QA-Engine</span>}
        </div>
        <button
          className="btn btn-ghost btn-sm"
          onClick={onToggleCollapse}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-label="Toggle sidebar"
        >
          {collapsed ? <ChevronRight size={15} /> : <ChevronLeft size={15} />}
        </button>
      </div>

      <nav className="nav-list" aria-label="Primary navigation">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon
          return (
            <button
              key={item.id}
              className={`nav-item ${active === item.id ? 'active' : ''}`}
              onClick={() => onSelect(item.id)}
              title={collapsed ? item.label : undefined}
            >
              <Icon size={16} />
              {!collapsed && <span>{item.label}</span>}
            </button>
          )
        })}
      </nav>

      <div className="sidebar-footer">
        <div className="status-row" title={backendOnline ? 'Backend API connected' : 'Backend API offline'}>
          <span className={`dot ${backendOnline ? 'ok' : 'off'}`} />
          {!collapsed && <span>API: {backendOnline ? 'Online' : 'Offline'}</span>}
        </div>
        <div className="status-row" title={neo4j?.connected ? 'Neo4j connected' : neo4j?.reason || 'Neo4j offline'}>
          <span className={`dot ${neo4j?.connected ? 'ok' : 'off'}`} />
          {!collapsed && <span>Neo4j: {neo4j?.connected ? 'Connected' : 'Offline'}</span>}
        </div>
        <button className="btn btn-sm" onClick={onToggleTheme} style={{ width: '100%' }}>
          {theme === 'light' ? <Moon size={14} /> : <Sun size={14} />}
          {!collapsed && <span>{theme === 'light' ? 'Dark Mode' : 'Light Mode'}</span>}
        </button>
      </div>
    </aside>
  )
}
