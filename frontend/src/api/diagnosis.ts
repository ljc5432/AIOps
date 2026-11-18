import { http } from './client'
import type { TaskRun } from './tasks'

const BASE = import.meta.env.VITE_API_BASE || ''

export interface DiagnosisRun {
  diagnosis_run_id: string
  task_id: string
  correlation_run_id: string
  status: string
  business_result_code: string | null
  started_at: string | null
  finished_at: string | null
  created_at: string
}

export interface DiagnosisRunList {
  total: number
  items: DiagnosisRun[]
}

export interface DiagnosisPhenomenon {
  event_id: string
  entities: string[]
  severity: string
  window: string
}

export interface DiagnosisCandidate {
  rank: number
  score: number
  entity_id: string
  entity_name: string
  evidence_summary: string
  uncertainty: string | null
}

export interface DiagnosisEvidence {
  ref_type: string
  ref_id: string
  summary: string
  available: boolean
}

export interface DiagnosisReport {
  correlation_run_id?: string
  phenomena: DiagnosisPhenomenon[]
  candidates: DiagnosisCandidate[]
  evidence: DiagnosisEvidence[]
  reasoning: string
  uncertainty: string
  to_confirm: string[]
  [key: string]: unknown
}

export interface ToolCall {
  tool: string
  available: boolean
  reason?: string | null
  items?: unknown
  [key: string]: unknown
}

export interface DiagnosisRunDetail {
  run: DiagnosisRun
  report: DiagnosisReport | null
  tool_calls: ToolCall[]
}

export function listRuns(): Promise<DiagnosisRunList> {
  return http<DiagnosisRunList>('/api/diagnosis/runs')
}

export function getRun(diagnosisRunId: string): Promise<DiagnosisRunDetail> {
  return http<DiagnosisRunDetail>(`/api/diagnosis/runs/${diagnosisRunId}`)
}

export function createRun(correlationRunId: string): Promise<TaskRun> {
  return http<TaskRun>('/api/diagnosis/runs', {
    method: 'POST',
    body: JSON.stringify({ correlation_run_id: correlationRunId }),
  })
}

/** 导出诊断报告为文件（md/json）。走 fetch+blob 触发浏览器下载，不经过 http()（http 固定解析 json）。 */
export async function exportRun(diagnosisRunId: string, format: 'md' | 'json' = 'md'): Promise<void> {
  const res = await fetch(`${BASE}/api/diagnosis/runs/${diagnosisRunId}/export?format=${format}`)
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    throw new Error(data?.error?.message || `导出失败: ${res.status}`)
  }
  const blob = await res.blob()
  // 优先使用服务端 Content-Disposition 指定的文件名，否则用 run 短码兜底
  const disp = res.headers.get('Content-Disposition') || ''
  let filename = `diag_${diagnosisRunId.slice(-8)}.${format}`
  const m = /filename="?([^";]+)"?/.exec(disp)
  if (m) filename = m[1]
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  URL.revokeObjectURL(url)
}
