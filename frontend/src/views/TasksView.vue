<script setup lang="ts">
import { onUnmounted, ref } from 'vue'
import { createTask, type TaskRun } from '../api/tasks'
import { startTaskPolling } from '../utils/taskPolling'
import { shortId, statusMeta } from '../utils/format'

const TERMINAL = new Set(['SUCCEEDED', 'PARTIAL_SUCCEEDED', 'FAILED', 'CANCELED', 'TIMED_OUT'])
const task = ref<TaskRun | null>(null)
const error = ref('')
const busy = ref(false)
const interrupted = ref(false)
let cancelPolling: (() => void) | null = null
function stopPolling() { cancelPolling?.(); cancelPolling = null; busy.value = false }
onUnmounted(stopPolling)
async function run() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const created = interrupted.value && task.value ? task.value : await createTask({ hello: 'stage0' })
    interrupted.value = false
    task.value = created
    if (TERMINAL.has(created.status)) { busy.value = false; return }
    cancelPolling = startTaskPolling(created.task_id, (current) => {
      task.value = current
      if (TERMINAL.has(current.status)) stopPolling()
    }, (failure) => { stopPolling(); interrupted.value = true; error.value = failure.message + '；任务已受理，请继续查询。' })
  } catch (e) { busy.value = false; error.value = (e as Error).message }
}
</script>

<template>
  <section>
    <h2>异步任务演示（创建 → 执行 → 状态查询）</h2>

    <div class="panel">
      <button @click="run" :disabled="busy">{{ interrupted ? '继续查询已受理任务' : '创建并执行 SAMPLE 任务' }}</button>
      <p v-if="error" class="err">{{ error }}</p>

      <div v-if="task">
        <div class="kv">
          <span class="k">任务 ID</span>
          <span class="mono" :title="task.task_id">{{ shortId(task.task_id) }}</span>
        </div>
        <div class="kv">
          <span class="k">状态</span>
          <span :class="['badge', 'badge-' + statusMeta(task.status).tone]">{{ statusMeta(task.status).label }}</span>
        </div>
        <div class="kv">
          <span class="k">业务结果码</span>
          <span>{{ task.business_result_code || '—' }}</span>
        </div>
        <div class="kv">
          <span class="k">输出</span>
          <span class="mono">{{ task.output_refs ?? '—' }}</span>
        </div>

        <h3>状态事件历史</h3>
        <ol class="events">
          <li v-for="e in task.events" :key="e.id">
            <span v-if="e.from_status" :class="['badge', 'badge-' + statusMeta(e.from_status).tone]">
              {{ statusMeta(e.from_status).label }}
            </span>
            <span v-else class="muted">—</span>
            <span class="arrow">→</span>
            <span :class="['badge', 'badge-' + statusMeta(e.to_status).tone]">{{ statusMeta(e.to_status).label }}</span>
            <small v-if="e.reason" class="muted">{{ e.reason }}</small>
          </li>
        </ol>
      </div>
    </div>
  </section>
</template>

<style scoped>
.events {
  margin: 8px 0 0;
  padding-left: 20px;
}
.events li {
  padding: 6px 0;
  font-size: 14px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.events .arrow {
  color: #9ca3af;
}
.events small {
  color: #9ca3af;
  font-size: 12px;
}
</style>
