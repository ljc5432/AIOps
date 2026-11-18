import { http } from './client'
import type { TaskRun } from './tasks'

const BASE = import.meta.env.VITE_API_BASE || ''

export interface DatasetVersion {
  dataset_version_id: string
  dataset_name: string
  version: string | null
  source_type: string | null
  source_id: string | null
  content_hash: string | null
  created_at: string
}

export interface DatasetTaskResponse {
  dataset: DatasetVersion
  task: TaskRun
}

export interface DatasetList {
  total: number
  items: DatasetVersion[]
}

export interface QualityIssue {
  id: number
  batch_id: string | null
  issue_code: string
  severity: string | null
  row_number: number | null
  message: string | null
  details: Record<string, unknown> | null
}

export interface BatchSummary {
  batch_id: string
  file_name: string | null
  format: string | null
  record_count: number
  quality_status: string | null
  quality_summary: Record<string, unknown> | null
}

export interface QualityReport {
  dataset_version_id: string
  batches: BatchSummary[]
  issues: QualityIssue[]
  summary: Record<string, unknown>
}

export interface MetricRecord {
  record_id: string
  event_time: string
  entity_id: string
  metric_name: string
  metric_value: number | null
  metric_unit: string | null
  metric_type: string | null
  instance_id: string | null
  attributes: Record<string, unknown> | null
}

export interface MetricList {
  total: number
  items: MetricRecord[]
}

export interface EntityMapping {
  entity_id: string
  external_entity_id: string
  entity_type: string | null
  source_id: string
}

export interface EntityMappingList {
  total: number
  items: EntityMapping[]
}

export interface GraphNode {
  entity_id: string | null
  node_type: string | null
  attributes: Record<string, unknown> | null
}

export interface GraphEdge {
  source_node_id: string | null
  target_node_id: string | null
  edge_type: string | null
  relation_id: string | null
}

export interface GraphSnapshot {
  graph_snapshot_id: string
  graph_type: string
  node_count: number
  edge_count: number
  created_at: string
  nodes: GraphNode[]
  edges: GraphEdge[]
}

export function createDataset(body: {
  dataset_name: string
  preset_scenario?: string
  case_dir?: string
  case_meta?: Record<string, unknown>
  auto_ingest?: boolean
}): Promise<DatasetTaskResponse> {
  return http<DatasetTaskResponse>('/api/datasets', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export async function uploadDataset(file: File, datasetName: string): Promise<DatasetTaskResponse> {
  const form = new FormData()
  form.append('file', file)
  form.append('dataset_name', datasetName)
  const res = await fetch(`${BASE}/api/datasets/upload`, { method: 'POST', body: form })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data?.error?.message || `上传失败: ${res.status}`)
  return data as DatasetTaskResponse
}

export function listDatasets(): Promise<DatasetList> {
  return http<DatasetList>('/api/datasets')
}

export function getDataset(id: string): Promise<DatasetVersion> {
  return http<DatasetVersion>(`/api/datasets/${id}`)
}

export function getQuality(id: string): Promise<QualityReport> {
  return http<QualityReport>(`/api/datasets/${id}/quality`)
}

export function getMetrics(
  id: string,
  params: {
    entity_id?: string
    metric_name?: string
    start?: string
    end?: string
    limit?: number
    offset?: number
  } = {},
): Promise<MetricList> {
  const qs = new URLSearchParams()
  Object.entries(params).forEach(([k, v]) => v != null && v !== '' && qs.set(k, String(v)))
  const suffix = qs.toString() ? `?${qs.toString()}` : ''
  return http<MetricList>(`/api/datasets/${id}/metrics${suffix}`)
}

export function buildGraph(id: string): Promise<DatasetTaskResponse> {
  return http<DatasetTaskResponse>(`/api/datasets/${id}/graph`, { method: 'POST' })
}

export function getGraph(id: string): Promise<GraphSnapshot> {
  return http<GraphSnapshot>(`/api/datasets/${id}/graph`)
}

export function getEntities(id: string): Promise<EntityMappingList> {
  return http<EntityMappingList>(`/api/datasets/${id}/entities`)
}
