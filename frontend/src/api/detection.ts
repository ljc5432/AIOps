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

/** 离线评价指标（由后端评价脚本写入，前端只读展示）。 */
export interface DetectionMetrics {
  precision?: number
  recall?: number
  f1?: number
  auc_roc?: number | null
  auc_pr?: number | null
  tp?: number
  fp?: number
  fn?: number
  matched?: number
  n_predicted?: number
  n_ground_truth?: number
  n_scored?: number
  n_results?: number
  n_unmapped?: number
  detector_key?: string | null
  match_grain?: string
  [key: string]: unknown
}

export interface DetectionEvaluation {
  evaluation_id: string
  detection_run_id: string
  match_grain: string | null
  label_source: string | null
  metrics: DetectionMetrics | null
  created_at: string
}

/** 主体 × 时间异常分数矩阵（entities × times）。 */
export interface DetectionHeatmap {
  detection_run_id: string
  entities: string[]
  entity_ids: string[]
  times: string[]
  values: (number | null)[][]
  labels: (string | null)[][]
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

export async function getRunResults(
  runId: string,
  params: { entity_id?: string; predicted_label?: string } = {},
): Promise<DetectionResultList> {
  const qs = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => v && qs.set(k, v))
  // 四个页面按运行聚合统计，不能把后端默认返回的前 100 条当成完整结果。
  qs.set('limit', '1000')
  const items: DetectionResult[] = []
  while (true) {
    qs.set('offset', String(items.length))
    const page = await http<DetectionResultList>(`/api/detection/runs/${runId}/results?${qs.toString()}`)
    items.push(...page.items)
    if (items.length >= page.total) return { total: page.total, items }
    if (!page.items.length) throw new Error('检测结果不完整，请刷新后重试。')
  }
}

/** 该检测运行最新的离线评价；未评价时为 null。 */
export function getRunEvaluation(runId: string): Promise<DetectionEvaluation | null> {
  return http<DetectionEvaluation | null>(`/api/detection/runs/${runId}/evaluation`)
}

/** 主体 × 时间异常分数矩阵。 */
export function getRunHeatmap(runId: string): Promise<DetectionHeatmap> {
  return http<DetectionHeatmap>(`/api/detection/runs/${runId}/heatmap`)
}
