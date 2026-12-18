export type WorkflowMode =
  | 'phase1_only'
  | 'phase1_and_2'
  | 'full_closed_loop'
  | 'phase2_from_saved'
  | 'phase3_from_saved'
  | 'single_intent'

export type NavSection =
  | 'overview'
  | 'phase1'
  | 'phase2'
  | 'phase3'
  | 'defects'
  | 'graph'
  | 'kb'
  | 'history'
  | 'settings'

export interface HealthResponse {
  status: string
  version: string
  schema_version: string
  active_jobs: number
  saved_runs_count: number
}

export interface Neo4jStatus {
  connected: boolean
  schema_version: string
  database: string
  reason?: string
  node_counts: Record<string, number>
}

export interface SavedRunSummary {
  run_id: string
  target_url: string
  architecture: string
  domain: string
  mode: string
  auth_scope: string
  origin_kind: 'live_run' | 'saved_research_run'
  started_at: string
  duration_seconds: number
  routes_visited: number
  routes_discovered: number
  templates_count: number
  functionalities_count: number
  entities_count: number
  apis_count: number
  has_phase2: boolean
  plan_id: string | null
  feasible_intents: number
  assertive_intents: number
  has_phase3: boolean
  report_id: string | null
  verdict_counts: Record<string, number>
  source_file: string
}

export interface StageLogEntry {
  timestamp: string
  stage: string
  message: string
}

export interface JobCreateRequest {
  workflow_mode: WorkflowMode
  target_url?: string
  saved_run_id?: string
  saved_plan_id?: string
  intent_id?: string
  mode: 'deterministic' | 'hybrid'
  strategy: 'adaptive' | 'risk_only' | 'coverage_only' | 'random'
  username?: string
  password?: string
  max_p1_actions: number
  max_p1_duration: number
  max_p3_iterations: number
  max_p3_duration: number
  allow_active_security: boolean
  persist_neo4j: boolean
  use_historical_memory: boolean
  headless: boolean
}

export interface JobState {
  job_id: string
  workflow_mode: WorkflowMode
  target_url: string
  mode: 'deterministic' | 'hybrid'
  strategy: string
  status: 'queued' | 'running' | 'cancelling' | 'completed' | 'cancelled' | 'failed'
  current_stage: string
  credentials_provided: boolean
  persist_neo4j: boolean
  use_historical_memory: boolean
  run_id: string | null
  plan_id: string | null
  report_id: string | null
  partial_artifacts_saved: boolean
  stage_logs: StageLogEntry[]
  live_metrics?: {
    current_url?: string
    actions_attempted?: number
    max_actions?: number
    templates?: number
    substates?: number
    controls?: number
    routes_visited?: number
    routes_discovered?: number
    apis?: number
    elapsed_seconds?: number
  }
  live_frame_seq?: number
  neo4j_status: Record<string, unknown>
  error: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
  elapsed_seconds: number
}

export interface RunBundle {
  run_id: string
  origin_kind: 'live_run' | 'saved_research_run'
  source_file: string
  phase1: Record<string, any>
  phase2: Record<string, any> | null
  phase3: Record<string, any> | null
}

export interface KnowledgeBaseResponse {
  testing_kb_count: number
  defect_kb_count: number
  testing_kb: Record<string, any>[]
  defect_kb: Record<string, any>[]
}
