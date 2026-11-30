import axios from 'axios'
import type {
  AnalysisResult, HistoryItem, PredictedLocation,
  BugExplanation, ProposedFix, RetrievedChunk,
} from '../types'

const API_BASE = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '')
const api = axios.create({ baseURL: API_BASE, timeout: Number(import.meta.env.VITE_REQUEST_TIMEOUT_MS || 1800000) })

// Direct backend URL — bypasses Vite proxy for long-running requests


export interface AnalyzeRequest {
  repo_url: string
  issue_description: string
  issue_id?: string
  run_verification?: boolean
  failure_logs?: string
  commit_sha?: string
  base_commit_sha?: string
  pr_number?: number
  use_memory?: boolean
  generate_regression_test?: boolean
  docker_image?: string
  test_command?: string
  rag_top_k?: number
}

export interface PRReview {
  pr_url: string
  title: string
  head_commit: string
  base_commit: string
  merge_base: string
  timestamp: string
  model: string
  summary: string
  findings: { file: string; line: number; severity: 'high' | 'medium' | 'low'; title: string; explanation: string; suggested_fix: string }[]
  recommendation: 'changes_requested' | 'needs_human_review'
  changed_files: string[]
  reviewed_files: string[]
  diff_truncated: boolean
  rejected_findings: number
  tests_status: string
  limitations: string
  token_usage: Record<string, number>
}

export async function reviewPullRequest(pr_url: string, instructions: string): Promise<PRReview> {
  return (await api.post<PRReview>('/pull-requests/review', { pr_url, instructions })).data
}

export interface ProgressEvent {
  type: 'started' | 'progress' | 'approach_done' | 'repo_stats' | 'predictions_ready' |
        'explanation_done' | 'fix_done' | 'completed' | 'error'
  stage?: string
  message?: string
  approach?: string
  status?: string
  predictions?: PredictedLocation[]
  top5_predictions?: PredictedLocation[]
  supporting_evidence?: PredictedLocation[]
  primary_predictions?: PredictedLocation[]
  pipeline_stages?: string[]
  chunk_details?: RetrievedChunk[]
  bug_explanation?: BugExplanation
  proposed_fix?: ProposedFix
  latency_ms?: number
  commit_hash?: string
  detected_language?: string
  total_functions?: number
  total_files?: number
  source_files?: number
  test_files?: number
  indexed_chunks?: number
  analysis_id?: string
  result?: AnalysisResult
  error?: string
  pipeline?: string[]
  embedding_model?: string
  embedding_backend?: string
  top_file?: string
  top_function?: string
  top_lines?: string
  num_source_predictions?: number
  num_test_predictions?: number
  context_size_chars?: number
  token_usage?: { prompt_tokens: number; completion_tokens: number; total_tokens: number }
  model?: string
  [key: string]: any
}

export async function analyzeRepositoryStream(
  req: AnalyzeRequest,
  onProgress: (event: ProgressEvent) => void,
): Promise<AnalysisResult> {
  const response = await fetch(API_BASE + '/repositories/analyze/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new Error(error.detail || 'HTTP ' + response.status)
  }
  if (!response.body) throw new Error('Streaming is unavailable.')
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    while (true) {
      const { value, done } = await reader.read()
      buffer = (buffer + decoder.decode(value, { stream: !done })).replace(/\r\n/g, '\n')
      let boundary: number
      while ((boundary = buffer.indexOf('\n\n')) >= 0) {
        const frame = buffer.slice(0, boundary)
        buffer = buffer.slice(boundary + 2)
        const lines = frame.split('\n')
        const event = lines.find(line => line.startsWith('event:'))?.slice(6).trim()
        const payload = lines.filter(line => line.startsWith('data:')).map(line => line.slice(5).trimStart()).join('\n')
        if (!event || !payload) continue
        const data = JSON.parse(payload)
        if (event === 'error') throw new Error(data.message || 'Analysis failed.')
        if (event === 'completed') {
          const result: AnalysisResult = data.result
          if (result.status === 'failed') throw new Error(result.error || 'Analysis failed.')
          for (const detail of result.approach_details ?? []) {
            onProgress({ type: 'approach_done', ...detail, predictions: detail.top5_predictions })
          }
          return result
        }
        onProgress({ ...data, type: event } as ProgressEvent)
      }
      if (done) throw new Error('Analysis stream ended before completion.')
    }
  } finally {
    await reader.cancel()
  }
}

export async function analyzeRepository(req: AnalyzeRequest): Promise<AnalysisResult> {
  const { data } = await api.post<AnalysisResult>('/repositories/analyze', req)
  return data
}

export async function getAnalysis(id: string): Promise<AnalysisResult> {
  const { data } = await api.get<AnalysisResult>(`/analysis/${id}`)
  return data
}

export async function listHistory(limit = 50): Promise<HistoryItem[]> {
  const { data } = await api.get<HistoryItem[]>('/history', { params: { limit } })
  return data
}

export async function clearHistory(): Promise<{ deleted_analyses: number; deleted_fixes: number }> {
  return (await api.delete('/history')).data
}

export async function checkHealth() {
  const { data } = await api.get('/health')
  return data
}

export async function runExperiment(payload: {
  bug_dataset_path: string
  repo_url: string
  approaches: string[]
  top_k?: number
  use_failure_logs?: boolean
}) {
  // Long timeout — each bug takes ~3 min with local LLM, 5 bugs = ~15 min
  const { data } = await api.post('/experiments/run', payload)
  return data
}


export async function getConfiguration() {
  return (await api.get('/configuration')).data
}

export async function getLatestExperiment() {
  return (await api.get('/experiments/latest')).data
}

export async function inspectDataset(path: string, repoUrl: string) {
  return (await api.post('/datasets/inspect', { bug_dataset_path: path, repo_url: repoUrl })).data
}


export async function getObservability() {
  return (await api.get('/observability')).data
}

export async function getMemoryEvaluation() {
  return (await api.get('/evaluation/memory')).data
}
