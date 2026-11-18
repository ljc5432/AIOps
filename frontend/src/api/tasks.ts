import { http } from './client'

export interface TaskEvent {
  id: number
  attempt: number
  from_status: string | null
  to_status: string
  reason: string | null
  occurred_at: string
}

export interface TaskRun {
  task_id: string
  task_type: string
  status: string
  business_result_code: string | null
  input_refs: Record<string, unknown> | null
  output_refs: Record<string, unknown> | null
  attempt_count: number
  error_summary: string | null
  created_at: string
  queued_at: string | null
  started_at: string | null
  finished_at: string | null
  events: TaskEvent[]
}

export function createTask(input?: Record<string, unknown>): Promise<TaskRun> {
  return http<TaskRun>('/api/tasks', {
    method: 'POST',
    body: JSON.stringify({ task_type: 'SAMPLE', input: input || {} }),
  })
}

export function getTask(taskId: string): Promise<TaskRun> {
  return http<TaskRun>(`/api/tasks/${taskId}`)
}
