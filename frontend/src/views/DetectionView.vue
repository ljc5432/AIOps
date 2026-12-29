<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import BaseChart from '../components/BaseChart.vue'
import { verticalGradient, type EChartsOption } from '../utils/chartTheme'
import { listDatasets, type DatasetVersion } from '../api/datasets'
import type { TaskRun } from '../api/tasks'
import { taskRunId, useTaskPolling } from '../utils/taskPolling'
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
import { useRunLink } from '../utils/useRunLink'

const detectors = ref<Detector[]>([])
const datasets = ref<DatasetVersion[]>([])
const runs = ref<DetectionRun[]>([])
const results = ref<DetectionResult[]>([])
const resultsTotal = ref(0)
const visibleRows = ref(100)
const selectedRunId = ref<string | null>(null)
const requestedRun = useRunLink(selectedRunId, onSelectRun)
const labelFilter = ref('')

const selectedDataset = ref('')
const selectedDetector = ref('')
const { creating, createError: error, interrupted, submit } = useTaskPolling('检测', onCompleted)
const resultsError = ref('')
const loadingResults = ref(false)
let taskVersion = 0
let resultsVersion = 0

onUnmounted(() => {
  taskVersion++
  resultsVersion++
})

async function loadAll() {
  const version = taskVersion
  try {
    const [d, ds, rs] = await Promise.all([listDetectors(), listDatasets(), listRuns()])
    if (version !== taskVersion) return
    detectors.value = d
    datasets.value = ds.items
    runs.value = rs.items
    if (!selectedDetector.value && d.length) selectedDetector.value = d[0].detector_key
    if (!selectedDataset.value && ds.items.length) selectedDataset.value = ds.items[0].dataset_version_id
    if (!selectedRunId.value) {
      const id = requestedRun() ?? rs.items[0]?.detection_run_id
      if (id) await onSelectRun(id)
    }
  } catch (e: unknown) {
    if (version === taskVersion) error.value = (e as Error).message
  }
}

function onCreate() {
  if (!selectedDataset.value) {
    error.value = '请先选择数据集'
    return
  }
  return submit(() => {
    taskVersion++
    return createRun({
      dataset_version_id: selectedDataset.value,
      detector_key: selectedDetector.value || undefined,
    })
  })
}

async function onCompleted(task: TaskRun) {
  const version = taskVersion
  const selection = resultsVersion
  const rs = await listRuns()
  if (version !== taskVersion) return
  runs.value = rs.items
  if (selection !== resultsVersion) return
  const id = taskRunId(task, rs.items, 'detection_run_id')
  if (id) await onSelectRun(id)
  else error.value = '检测已完成，但未找到本次任务对应的检测运行。'
}

async function onSelectRun(runId: string) {
  selectedRunId.value = runId
  labelFilter.value = ''
  await loadResults(runId)
}

async function loadResults(runId: string) {
  const version = ++resultsVersion
  visibleRows.value = 100
  results.value = []
  resultsTotal.value = 0
  resultsError.value = ''
  loadingResults.value = true
  try {
    const resp = await getRunResults(runId, { predicted_label: labelFilter.value || undefined })
    if (version !== resultsVersion) return
    results.value = resp.items
    resultsTotal.value = resp.total
  } catch (e: unknown) {
    if (version === resultsVersion) resultsError.value = (e as Error).message
  } finally {
    if (version === resultsVersion) loadingResults.value = false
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

// ---------- 量化视图：基于已加载的检测结果聚合 ----------
const anomalousCount = computed(
  () => results.value.filter((r) => r.predicted_label === 'ANOMALOUS').length,
)
const normalCount = computed(
  () => results.value.filter((r) => r.predicted_label === 'NORMAL').length,
)
const avgScore = computed(() => {
  const scores = results.value
    .map((r) => r.anomaly_score)
    .filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
  if (!scores.length) return null
  return scores.reduce((a, b) => a + b, 0) / scores.length
})

const labelCounts = computed(() => {
  let anomalous = 0
  let normal = 0
  for (const r of results.value) {
    if (r.predicted_label === 'ANOMALOUS') anomalous++
    else if (r.predicted_label === 'NORMAL') normal++
  }
  const data = [
    { name: '异常 ANOMALOUS', value: anomalous },
    { name: '正常 NORMAL', value: normal },
  ]
  return data.filter((d) => d.value > 0)
})

const scoreHistogram = computed(() => {
  const scores = results.value
    .map((r) => r.anomaly_score)
    .filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
  if (!scores.length) return null
  const min = Math.min(...scores)
  const max = Math.max(...scores)
  const span = max - min || 1
  const n = 10
  const labels = Array.from(
    { length: n },
    (_, i) => `${(min + (span * i) / n).toFixed(2)}~${(min + (span * (i + 1)) / n).toFixed(2)}`,
  )
  const anomalous = new Array(n).fill(0)
  const normal = new Array(n).fill(0)
  for (const r of results.value) {
    const s = r.anomaly_score
    if (typeof s !== 'number' || !Number.isFinite(s)) continue
    let idx = Math.floor(((s - min) / span) * n)
    if (idx >= n) idx = n - 1
    if (idx < 0) idx = 0
    if (r.predicted_label === 'ANOMALOUS') anomalous[idx]++
    else normal[idx]++
  }
  return { labels, anomalous, normal }
})

const histogramOption = computed<EChartsOption>(() => {
  const h = scoreHistogram.value
  return {
    grid: { left: 8, right: 16, top: 34, bottom: 8, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    legend: { top: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
    xAxis: {
      type: 'category',
      data: h?.labels ?? [],
      axisLabel: { interval: 0, rotate: 30, fontSize: 10 },
    },
    yAxis: { type: 'value', minInterval: 1 },
    series: [
      {
        name: '异常',
        type: 'bar',
        stack: 'score',
        barMaxWidth: 32,
        data: h?.anomalous ?? [],
        itemStyle: { color: 'rgba(251,113,133,.9)' },
      },
      {
        name: '正常',
        type: 'bar',
        stack: 'score',
        barMaxWidth: 32,
        data: h?.normal ?? [],
        itemStyle: { color: 'rgba(34,211,238,.75)', borderRadius: [3, 3, 0, 0] },
      },
    ],
  }
})

const labelOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
  legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
  series: [
    {
      type: 'pie',
      radius: ['52%', '74%'],
      center: ['50%', '44%'],
      label: { show: false },
      data: labelCounts.value,
    },
  ],
}))

/** 最近 8 次运行的异常/正常构成（来自 result_summary，不重算）。 */
const runCompare = computed(() => {
  const recent = runs.value.slice(0, 8).reverse()
  return recent.map((r) => {
    const summary = (r.result_summary ?? {}) as Record<string, unknown>
    const total = typeof summary.total === 'number' ? summary.total : 0
    const anomalous = typeof summary.anomalous === 'number' ? summary.anomalous : 0
    return {
      label: shortId(r.detection_run_id),
      anomalous,
      normal: Math.max(0, total - anomalous),
    }
  })
})

const runCompareOption = computed<EChartsOption>(() => ({
  grid: { left: 8, right: 16, top: 34, bottom: 8, containLabel: true },
  tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
  legend: { top: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
  xAxis: {
    type: 'category',
    data: runCompare.value.map((r) => r.label),
    axisLabel: { interval: 0, rotate: 30, fontSize: 10 },
  },
  yAxis: { type: 'value', minInterval: 1 },
  series: [
    {
      name: '异常',
      type: 'bar',
      stack: 'run',
      barMaxWidth: 34,
      data: runCompare.value.map((r) => r.anomalous),
      itemStyle: { color: verticalGradient('rgba(251,113,133,.95)', 'rgba(251,113,133,.35)') },
    },
    {
      name: '正常',
      type: 'bar',
      stack: 'run',
      barMaxWidth: 34,
      data: runCompare.value.map((r) => r.normal),
      itemStyle: { color: verticalGradient('rgba(34,211,238,.85)', 'rgba(34,211,238,.2)') },
    },
  ],
}))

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
      <button @click="onCreate" :disabled="creating">{{ creating ? '执行中…' : interrupted ? '继续查询已受理任务' : '创建并执行检测' }}</button>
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
              <button :aria-pressed="selectedRunId === r.detection_run_id" @click="onSelectRun(r.detection_run_id)">
                {{ selectedRunId === r.detection_run_id ? '当前结果' : '查看结果' }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
      <p v-else>暂无检测运行</p>
    </div>

    <!-- 量化视图 -->
    <div class="panel">
      <h3>量化视图</h3>
      <p class="chart-note">
        运行对比取自各运行 result_summary（total/anomalous）；分数直方图与标签分布基于当前选中运行的结果明细。
      </p>
      <div class="stat-tiles">
        <div class="stat-tile">
          <div class="stat-label">运行总数</div>
          <div class="stat-value">{{ runs.length }}</div>
          <div class="stat-hint">已登记的检测运行</div>
        </div>
        <div class="stat-tile">
          <div class="stat-label">当前结果数</div>
          <div class="stat-value">{{ resultsTotal }}</div>
          <div class="stat-hint">选中运行的结果明细条数</div>
        </div>
        <div class="stat-tile">
          <div class="stat-label">异常 / 正常</div>
          <div class="stat-value">{{ anomalousCount }} / {{ normalCount }}</div>
          <div class="stat-hint">按 predicted_label 统计</div>
        </div>
        <div class="stat-tile">
          <div class="stat-label">平均异常分数</div>
          <div class="stat-value">{{ avgScore === null ? '—' : avgScore.toFixed(4) }}</div>
          <div class="stat-hint">当前结果 anomaly_score 均值</div>
        </div>
      </div>
    </div>

    <div class="chart-grid chart-grid-3">
      <div class="panel chart-card">
        <h4>异常分数直方图</h4>
        <BaseChart v-if="scoreHistogram" :option="histogramOption" :height="260" />
        <div v-else class="chart-empty">选择一次运行查看结果分布</div>
      </div>
      <div class="panel chart-card">
        <h4>预测标签分布</h4>
        <BaseChart v-if="labelCounts.length" :option="labelOption" :height="260" />
        <div v-else class="chart-empty">暂无结果标签</div>
      </div>
      <div class="panel chart-card">
        <h4>运行对比（异常/正常）</h4>
        <BaseChart v-if="runCompare.length" :option="runCompareOption" :height="260" />
        <div v-else class="chart-empty">暂无检测运行</div>
      </div>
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
      <p v-if="loadingResults">正在加载检测结果…</p>
      <p v-else-if="resultsError" class="err">{{ resultsError }}</p>
      <table v-else-if="results.length" class="tbl">
        <thead>
          <tr>
            <th>检测对象</th>
            <th>开始时间</th>
            <th>异常分数</th>
            <th>预测标签</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="it in results.slice(0, visibleRows)" :key="it.detection_result_id">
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
      <button v-if="results.length > visibleRows" @click="visibleRows += 100">显示更多（已显示 {{ visibleRows }} 条）</button>
    </div>
  </section>
</template>
