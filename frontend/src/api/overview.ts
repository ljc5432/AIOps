import { http } from './client'
import type { CorrelationEvaluation, CorrelationRun } from './correlation'
import type { DatasetVersion } from './datasets'
import type { DetectionEvaluation, DetectionRun } from './detection'
import type { DiagnosisRun } from './diagnosis'

export interface OverviewKpi {
  key: string
  label: string
  value: number | null
  unit: string | null
  hint: string | null
}

export interface OverviewLatest {
  detection: DetectionRun | null
  correlation: CorrelationRun | null
  diagnosis: DiagnosisRun | null
}

export interface OverviewSummary {
  dataset: DatasetVersion | null
  counts: Record<string, number>
  kpis: OverviewKpi[]
  latest: OverviewLatest
  detection_evaluation: DetectionEvaluation | null
  correlation_evaluation: CorrelationEvaluation | null
}

/** 态势总览：单次请求返回全链路计数、KPI 与最新运行。 */
export function getOverviewSummary(datasetVersionId?: string): Promise<OverviewSummary> {
  const suffix = datasetVersionId ? `?dataset_version_id=${encodeURIComponent(datasetVersionId)}` : ''
  return http<OverviewSummary>(`/api/overview/summary${suffix}`)
}
