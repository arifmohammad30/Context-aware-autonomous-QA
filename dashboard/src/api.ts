import type {
  HealthResponse,
  JobCreateRequest,
  JobState,
  KnowledgeBaseResponse,
  Neo4jStatus,
  RunBundle,
  SavedRunSummary,
} from './types'

export const API_BASE =
  (import.meta as any).env?.VITE_API_BASE || 'http://127.0.0.1:8000'

async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  })
  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const err = await res.json()
      if (err?.detail) detail = String(err.detail)
    } catch {
      // ignore
    }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export const api = {
  health: () => apiJson<HealthResponse>('/api/v5/health'),
  neo4jStatus: () => apiJson<Neo4jStatus>('/api/v5/neo4j/status'),
  listRuns: () => apiJson<SavedRunSummary[]>('/api/v5/runs'),
  getRun: (runId: string) => apiJson<RunBundle>(`/api/v5/runs/${encodeURIComponent(runId)}`),
  getKnowledgeBases: () => apiJson<KnowledgeBaseResponse>('/api/v5/kb'),
  listJobs: () => apiJson<JobState[]>('/api/v5/jobs'),
  getJob: (jobId: string) => apiJson<JobState>(`/api/v5/jobs/${encodeURIComponent(jobId)}`),
  createJob: (req: JobCreateRequest) =>
    apiJson<JobState>('/api/v5/jobs', {
      method: 'POST',
      body: JSON.stringify(req),
    }),
  cancelJob: (jobId: string) =>
    apiJson<JobState>(`/api/v5/jobs/${encodeURIComponent(jobId)}/cancel`, {
      method: 'POST',
    }),
}
