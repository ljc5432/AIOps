import { onUnmounted, ref } from 'vue'
import { getTask, type TaskRun } from '../api/tasks'
import { HttpError } from '../api/client'

const TERMINAL = new Set(['SUCCEEDED', 'PARTIAL_SUCCEEDED', 'FAILED', 'CANCELED', 'TIMED_OUT'])

/** One request at a time; back off with jitter and pause while the page is hidden. */
export function startTaskPolling(taskId: string, onTask: (task: TaskRun) => void | Promise<void>,
  onError: (error: Error) => void): () => void {
  let stopped = false
  let timer: number | null = null
  let delay = 1000
  let failures = 0
  function schedule(ms: number) { timer = window.setTimeout(check, ms + Math.random() * 250) }
  async function check() {
    if (stopped) return
    if (document.hidden) { schedule(3000); return }
    try {
      const task = await getTask(taskId)
      if (stopped) return
      await onTask(task)
      if (TERMINAL.has(task.status)) return
      failures = 0
      delay = Math.min(5000, delay * 1.25)
    } catch (error) {
      if (stopped) return
      const transient = error instanceof TypeError || error instanceof HttpError &&
        (error.status === 429 || error.status >= 500)
      if (!transient || ++failures >= 8) { onError(error as Error); return }
      delay = Math.max(Math.min(30000, delay * 2), error instanceof HttpError ? error.retryAfterMs : 0)
    }
    if (!stopped) schedule(delay)
  }
  schedule(0)
  return () => { stopped = true; if (timer !== null) window.clearTimeout(timer) }
}

/** 同步完成时直接取结果，异步执行时串行查询，同一页面只允许一个创建请求。 */
export function useTaskPolling(label: string, onSuccess: (task: TaskRun) => Promise<void>) {
  const creating = ref(false)
  const createError = ref('')
  const interrupted = ref(false)
  let pendingTaskId = ''
  let stopPolling: (() => void) | null = null
  let disposed = false

  onUnmounted(() => {
    disposed = true
    stopPolling?.()
  })

  async function check(request: () => Promise<TaskRun>) {
    try {
      const task = await request()
      if (disposed) return
      if (!TERMINAL.has(task.status)) {
        if (!task.task_id) throw new Error(label + '任务缺少任务 ID，无法查询执行进度。')
        pendingTaskId = task.task_id
        stopPolling = startTaskPolling(task.task_id, async (current) => {
          if (TERMINAL.has(current.status)) await check(() => Promise.resolve(current))
        }, (error) => {
          createError.value = error.message + '；任务已受理，点击继续查询进度。'
          interrupted.value = true
          creating.value = false
        })
        return
      }
      pendingTaskId = ''
      interrupted.value = false
      if (task.status === 'SUCCEEDED' || task.status === 'PARTIAL_SUCCEEDED') {
        await onSuccess(task)
      } else {
        createError.value = task.error_summary || label + '任务未完成（' + task.status + '）'
      }
    } catch (e) {
      if (!disposed) {
        createError.value = (e as Error).message
        interrupted.value = !!pendingTaskId
      }
    }
    if (!disposed) creating.value = false
  }

  function submit(create: () => Promise<TaskRun>) {
    if (disposed || creating.value) return
    creating.value = true
    createError.value = ''
    interrupted.value = false
    stopPolling?.()
    return check(pendingTaskId ? () => getTask(pendingTaskId) : create)
  }

  return { creating, createError, interrupted, submit }
}

/** 并发任务可能比当前任务晚写入，不能把列表第一行视为本次结果。 */
export function taskRunId<K extends string>(
  task: TaskRun,
  runs: Array<{ task_id: string | null } & Record<K, string>>,
  key: K,
): string | undefined {
  const id = task.output_refs?.[key]
  if (typeof id === 'string' && id) return id
  if (task.task_id) return runs.find((run) => run.task_id === task.task_id)?.[key]
}
