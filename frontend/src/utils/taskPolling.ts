import { onUnmounted, ref } from 'vue'
import { getTask, type TaskRun } from '../api/tasks'

const TERMINAL = new Set(['SUCCEEDED', 'PARTIAL_SUCCEEDED', 'FAILED', 'CANCELED', 'TIMED_OUT'])

/** 同步完成时直接取结果，异步执行时串行查询，同一页面只允许一个创建请求。 */
export function useTaskPolling(label: string, onSuccess: (task: TaskRun) => Promise<void>) {
  const creating = ref(false)
  const createError = ref('')
  let timer: number | null = null
  let disposed = false

  onUnmounted(() => {
    disposed = true
    if (timer !== null) window.clearTimeout(timer)
  })

  async function check(request: () => Promise<TaskRun>) {
    try {
      const task = await request()
      if (disposed) return
      if (!TERMINAL.has(task.status)) {
        if (!task.task_id) throw new Error(label + '任务缺少任务 ID，无法查询执行进度。')
        timer = window.setTimeout(() => check(() => getTask(task.task_id)), 1000)
        return
      }
      if (task.status === 'SUCCEEDED' || task.status === 'PARTIAL_SUCCEEDED') {
        await onSuccess(task)
      } else {
        createError.value = task.error_summary || label + '任务未完成（' + task.status + '）'
      }
    } catch (e) {
      if (!disposed) createError.value = (e as Error).message
    }
    if (!disposed) creating.value = false
  }

  function submit(create: () => Promise<TaskRun>) {
    if (disposed || creating.value) return
    creating.value = true
    createError.value = ''
    return check(create)
  }

  return { creating, createError, submit }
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
