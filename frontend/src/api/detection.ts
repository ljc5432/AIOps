import { http } from './client'
import type { TaskRun } from './tasks'

export interface Detector {
  detector_key: string
  version: string
  name: string
  detector_type: string | null
  description: string | null
  default_config: Record<string, unknown> | null
}

export interface DetectionRun {
  detection_run_id: string
  task_id: string | null
  dataset_version_id: string | null
  detector_version_id: string | null
  detector_key: string | null
  config: Record<string, unknown> | null
  window_start: string | null
  window_end: string | null
  started_at: string | null
  finished_at: string | null
  result_summary: Record<string, unknown> | null
}

export interface DetectionRunList {
  total: number
  items: DetectionRun[]
}

export interface DetectionResult {
  detection_result_id: string
  detection_run_id: string
  detector_version_id: string | null
  subject_type: string
  subject_id: string
  subject_name: string | null
  start_time: string
  end_time: string
  raw_score: number | null
  anomaly_score: number | null
  predicted_label: string | null
  source_refs: Record<string, unknown> | null
  attributes: Record<string, unknown> | null
}

export interface DetectionResultList {
  total: number
  items: DetectionResult[]
}

export function listDetectors(): Promise<Detector[]> {
  return http<Detector[]>('/api/detection/detectors')
}

export function createRun(body: {
  dataset_version_id: string
  detector_key?: string
  config?: Record<string, unknown>
}): Promise<TaskRun> {
  return http<TaskRun>('/api/detection/runs', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function listRuns(): Promise<DetectionRunList> {
  return http<DetectionRunList>('/api/detection/runs')
}

export function getRun(runId: string): Promise<DetectionRun> {
  return http<DetectionRun>(`/api/detection/runs/${runId}`)
}

export function getRunResults(
  runId: string,
  params: { entity_id?: string; predicted_label?: string } = {},
): Promise<DetectionResultList> {
  const qs = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => v && qs.set(k, v))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return http<DetectionResultList>(`/api/detection/runs/${runId}/results${suffix}`)
}
