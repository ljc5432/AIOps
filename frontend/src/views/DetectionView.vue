<script setup lang="ts">
import { onMounted, onUnmounted, ref } from 'vue'
import { listDatasets, type DatasetVersion } from '../api/datasets'
import { getTask, type TaskRun } from '../api/tasks'
import {
  createRun,
  getRunResults,
  listDetectors,
  listRuns,
  type DetectionResult,
  type DetectionRun,
  type Detector,
} from '../api/detection'
import { shortId } from '../utils/format'

const TERMINAL = new Set(['SUCCEEDED', 'PARTIAL_SUCCEEDED', 'FAILED', 'CANCELED', 'TIMED_OUT'])

const detectors = ref<Detector[]>([])
const datasets = ref<DatasetVersion[]>([])
const runs = ref<DetectionRun[]>([])
const results = ref<DetectionResult[]>([])
const resultsTotal = ref(0)
const selectedRunId = ref<string | null>(null)
const labelFilter = ref('')

const selectedDataset = ref('')
const selectedDetector = ref('')
const creating = ref(false)
const error = ref('')
let timer: number | null = null

function stopPolling() {
  if (timer !== null) {
    clearInterval(timer)
    timer = null
  }
}

onUnmounted(stopPolling)

async function loadAll() {
  try {
    const [d, ds, rs] = await Promise.all([listDetectors(), listDatasets(), listRuns()])
    detectors.value = d
    datasets.value = ds.items
    runs.value = rs.items
    if (!selectedDetector.value && d.length) selectedDetector.value = d[0].detector_key
    if (!selectedDataset.value && ds.items.length) selectedDataset.value = ds.items[0].dataset_version_id
  } catch (e: unknown) {
    error.value = (e as Error).message
  }
}

async function onCreate() {
  if (!selectedDataset.value) {
    error.value = '请先选择数据集'
    return
  }
  creating.value = true
  error.value = ''
  stopPolling()
  try {
    const task: TaskRun = await createRun({
      dataset_version_id: selectedDataset.value,
      detector_key: selectedDetector.value || undefined,
    })
    timer = window.setInterval(async () => {
      const t = await getTask(task.task_id)
      if (TERMINAL.has(t.status)) {
        stopPolling()
        creating.value = false
        await loadAll()
      }
    }, 1000)
  } catch (e: unknown) {
    creating.value = false
    error.value = (e as Error).message
  }
}

async function onSelectRun(runId: string) {
  selectedRunId.value = runId
  labelFilter.value = ''
  await loadResults(runId)
}

async function loadResults(runId: string) {
  try {
    const resp = await getRunResults(runId, { predicted_label: labelFilter.value || undefined })
    results.value = resp.items
    resultsTotal.value = resp.total
  } catch (e: unknown) {
    error.value = (e as Error).message
  }
}

function fmt(v: unknown): string {
  return v === null || v === undefined ? '—' : String(v)
}

function fmtSummary(v: Record<string, unknown> | null): string {
  if (!v || typeof v !== 'object') return fmt(v)
  return Object.entries(v)
    .map(([k, val]) => `${k}: ${val}`)
    .join(', ')
}

function datasetName(dsvId: string | null): string {
  if (!dsvId) return '—'
  const d = datasets.value.find((x) => x.dataset_version_id === dsvId)
  return d ? d.dataset_name : shortId(dsvId)
}

function detectorName(key: string | null): string {
  if (!key) return '—'
  const d = detectors.value.find((x) => x.detector_key === key)
  return d ? d.name : key
}

function entityLabel(it: DetectionResult): string {
  return it.subject_name || shortId(it.subject_id)
}

onMounted(loadAll)
</script>

<template>
  <section>
    <h2>异常检测</h2>

    <div class="panel">
      <h3>创建检测运行</h3>
      <label>
        数据集：
        <select v-model="selectedDataset">
          <option v-for="d in datasets" :key="d.dataset_version_id" :value="d.dataset_version_id">
            {{ d.dataset_name }} ({{ shortId(d.dataset_version_id) }})
          </option>
        </select>
      </label>
      <label>
        检测器：
        <select v-model="selectedDetector">
          <option v-for="dt in detectors" :key="dt.detector_key" :value="dt.detector_key">
            {{ dt.name }} ({{ dt.detector_key }})
          </option>
        </select>
      </label>
      <button @click="onCreate" :disabled="creating">{{ creating ? '执行中…' : '创建并执行检测' }}</button>
      <p v-if="error" class="err">{{ error }}</p>
    </div>

    <div class="panel">
      <h3>检测运行（{{ runs.length }}）</h3>
      <table v-if="runs.length" class="tbl">
        <thead>
          <tr>
            <th>运行 ID</th>
            <th>检测器</th>
            <th>数据集</th>
            <th>结果摘要</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in runs" :key="r.detection_run_id">
            <td class="mono" :title="r.detection_run_id">{{ shortId(r.detection_run_id) }}</td>
            <td>{{ detectorName(r.detector_key) }}</td>
            <td :title="r.dataset_version_id ?? undefined">{{ datasetName(r.dataset_version_id) }}</td>
            <td>{{ fmtSummary(r.result_summary) }}</td>
            <td>
              <button @click="onSelectRun(r.detection_run_id)">查看结果</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else>暂无检测运行</p>
    </div>

    <div v-if="selectedRunId" class="panel">
      <h3>检测结果（共 {{ resultsTotal }} 条）— <span class="mono" :title="selectedRunId">{{ shortId(selectedRunId) }}</span></h3>
      <label>
        按标签过滤：
        <select v-model="labelFilter" @change="loadResults(selectedRunId)">
          <option value="">全部</option>
          <option value="ANOMALOUS">异常</option>
          <option value="NORMAL">正常</option>
        </select>
      </label>
      <table v-if="results.length" class="tbl">
        <thead>
          <tr>
            <th>检测对象</th>
            <th>开始时间</th>
            <th>异常分数</th>
            <th>预测标签</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="it in results" :key="it.detection_result_id">
            <td :title="it.subject_id">{{ entityLabel(it) }}</td>
            <td class="mono">{{ it.start_time }}</td>
            <td class="mono">{{ fmt(it.anomaly_score) }}</td>
            <td>
              <span :class="it.predicted_label === 'ANOMALOUS' ? 'tag-anom' : 'tag-norm'">
                {{ it.predicted_label === 'ANOMALOUS' ? '异常' : '正常' }}
              </span>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else>无结果</p>
    </div>
  </section>
</template>
