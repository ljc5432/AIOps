import { http } from './client'
import type { TaskRun } from './tasks'

export interface CorrelationRun {
  correlation_run_id: string
  task_id: string | null
  detection_run_id: string
  dataset_version_id: string | null
  started_at: string | null
  finished_at: string | null
  result_summary: { events?: number; candidates?: number } | null
  created_at: string
}

export interface CorrelationRunList {
  total: number
  items: CorrelationRun[]
}

export interface AnomalyEvent {
  anomaly_event_id: string
  correlation_run_id: string
  event_start: string
  event_end: string
  participant_entities: string[]
  participant_names: string[]
  severity: string | null
  time_relation: Record<string, unknown> | null
  source_refs: Record<string, unknown> | null
}

export interface EvidenceItem {
  type: string
  summary: string
  ref: unknown
}

export interface RootCauseCandidate {
  root_cause_candidate_id: string
  correlation_run_id: string
  rank: number
  score: number
  entity_id: string
  entity_name: string | null
  evidence: EvidenceItem[]
  uncertainty: string | null
}

export interface CorrelationRunDetail {
  run: CorrelationRun
  events: AnomalyEvent[]
  candidates: RootCauseCandidate[]
}

/** 根因 Top-k 离线评价指标（由后端评价脚本写入，前端只读展示）。 */
export interface CorrelationMetrics {
  expected_root_cause?: string
  predicted_top1?: string | null
  predicted_top1_score?: number | null
  candidate_count?: number
  n_unmapped?: number
  root_cause_rank?: number | null
  top1_hit?: boolean
  top3_hit?: boolean
  impacted_recall?: number | null
  path_coverage?: number | null
  [key: string]: unknown
}

export interface CorrelationEvaluation {
  evaluation_id: string
  correlation_run_id: string
  label_source: string | null
  metrics: CorrelationMetrics | null
  created_at: string
}

export function listRuns(): Promise<CorrelationRunList> {
  return http<CorrelationRunList>('/api/correlation/runs')
}

export function getRun(runId: string): Promise<CorrelationRunDetail> {
  return http<CorrelationRunDetail>(`/api/correlation/runs/${runId}`)
}

export function createRun(detectionRunId: string): Promise<TaskRun> {
  return http<TaskRun>('/api/correlation/runs', {
    method: 'POST',
    body: JSON.stringify({ detection_run_id: detectionRunId }),
  })
}

/** 该关联运行最新的根因 Top-k 离线评价；未评价时为 null。 */
export function getRunEvaluation(runId: string): Promise<CorrelationEvaluation | null> {
  return http<CorrelationEvaluation | null>(`/api/correlation/runs/${runId}/evaluation`)
}
