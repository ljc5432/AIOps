<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import BaseChart from '../components/BaseChart.vue'
import { startTaskPolling } from '../utils/taskPolling'
import { PALETTE, verticalGradient, type EChartsOption } from '../utils/chartTheme'
import {
  buildGraph,
  createDataset,
  getGraph,
  getMetrics,
  getQuality,
  listDatasets,
  uploadDataset,
  type DatasetVersion,
  type GraphSnapshot,
  type MetricList,
  type QualityReport,
} from '../api/datasets'
import { shortId } from '../utils/format'

const TERMINAL = new Set(['SUCCEEDED', 'PARTIAL_SUCCEEDED', 'FAILED', 'CANCELED', 'TIMED_OUT'])

const datasets = ref<DatasetVersion[]>([])
const selected = ref<DatasetVersion | null>(null)
const quality = ref<QualityReport | null>(null)
const metrics = ref<MetricList | null>(null)
const graph = ref<GraphSnapshot | null>(null)
const error = ref('')

// 上传
const uploadName = ref('upload')
const fileInput = ref<HTMLInputElement | null>(null)

// metrics 查询过滤
const filterEntity = ref('')
const metricsLoading = ref(false)
const focusMetric = ref('')

const busy = ref(false)
const interruptedTaskId = ref('')
let interruptedOnDone: (() => void | Promise<void>) | undefined
let cancelPolling: (() => void) | null = null
function stopPolling() { cancelPolling?.(); cancelPolling = null; busy.value = false }
onUnmounted(stopPolling)
function pollTask(taskId: string, onDone?: () => void | Promise<void>) {
  cancelPolling?.()
  interruptedTaskId.value = ''
  interruptedOnDone = onDone
  busy.value = true
  cancelPolling = startTaskPolling(taskId, async (task) => {
    if (!TERMINAL.has(task.status)) return
    stopPolling()
    if (task.status === 'SUCCEEDED' || task.status === 'PARTIAL_SUCCEEDED') {
      await refresh()
      await onDone?.()
    } else { error.value = task.error_summary || `任务结束：${task.status}` }
  }, (failure) => {
    cancelPolling?.(); cancelPolling = null
    interruptedTaskId.value = taskId
    error.value = `${failure.message}；任务已受理，请继续查询进度。`
  })
}

async function refresh() {
  const list = await listDatasets()
  datasets.value = list.items
  if (selected.value) {
    const still = list.items.find((d) => d.dataset_version_id === selected.value!.dataset_version_id)
    selected.value = still || null
  }
}

async function importPreset() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    const created = await createDataset({ dataset_name: 'core_scenario', preset_scenario: 'core_scenario' })
    selected.value = created.dataset
    if (created.task) pollTask(created.task.task_id)
    else { busy.value = false; await refresh() }
  } catch (e: unknown) {
    busy.value = false
    error.value = (e as Error).message
  }
}

async function onUpload() {
  if (busy.value) return
  error.value = ''
  const f = fileInput.value?.files?.[0]
  if (!f) {
    error.value = '请先选择文件'
    return
  }
  busy.value = true
  try {
    const created = await uploadDataset(f, uploadName.value || 'upload')
    selected.value = created.dataset
    if (created.task) pollTask(created.task.task_id)
    else { busy.value = false; await refresh() }
  } catch (e: unknown) {
    busy.value = false
    error.value = (e as Error).message
  }
}

async function selectDataset(d: DatasetVersion) {
  selected.value = d
  error.value = ''
  quality.value = null
  metrics.value = null
  graph.value = null
  try {
    quality.value = await getQuality(d.dataset_version_id)
    await loadMetrics()
  } catch (e: unknown) {
    error.value = (e as Error).message
  }
}

async function loadMetrics() {
  if (!selected.value) return
  metricsLoading.value = true
  try {
    metrics.value = await getMetrics(selected.value.dataset_version_id, {
      entity_id: filterEntity.value || undefined,
    })
  } catch (e: unknown) {
    error.value = (e as Error).message
  } finally {
    metricsLoading.value = false
  }
}

// ---------- 量化视图（全部基于已加载的真实数据聚合，不构造指标） ----------
const metricNames = computed(() =>
  [...new Set((metrics.value?.items ?? []).map((m) => m.metric_name))].sort(),
)

watch(metricNames, (names) => {
  if (!names.includes(focusMetric.value)) focusMetric.value = names[0] ?? ''
})

/** 各实体记录数（取前 8），用于数据量分布。 */
const entityVolume = computed(() => {
  const counts = new Map<string, number>()
  for (const m of metrics.value?.items ?? []) {
    counts.set(m.entity_id, (counts.get(m.entity_id) ?? 0) + 1)
  }
  return [...counts.entries()]
    .map(([id, count]) => ({ id, count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 8)
})

/** 质量问题按问题码汇总。 */
const issueByCode = computed(() => {
  const counts = new Map<string, number>()
  for (const i of quality.value?.issues ?? []) {
    counts.set(i.issue_code, (counts.get(i.issue_code) ?? 0) + 1)
  }
  return [...counts.entries()]
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value)
})

/** 选中指标下，按实体拆分的多序列折线。 */
const trendOption = computed<EChartsOption>(() => {
  const items = (metrics.value?.items ?? []).filter(
    (m) => m.metric_name === focusMetric.value && m.metric_value !== null,
  )
  const byEntity = new Map<string, [string, number][]>()
  for (const m of items) {
    const list = byEntity.get(m.entity_id) ?? []
    list.push([m.event_time, m.metric_value as number])
    byEntity.set(m.entity_id, list)
  }
  const entities = [...byEntity.entries()]
    .sort((a, b) => b[1].length - a[1].length)
    .slice(0, 6)
  return {
    grid: { left: 8, right: 18, top: 34, bottom: 6, containLabel: true },
    tooltip: { trigger: 'axis' },
    legend: { top: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
    xAxis: { type: 'time' },
    yAxis: { type: 'value', scale: true },
    series: entities.map(([entityId, points], i) => ({
      name: shortId(entityId),
      type: 'line',
      smooth: true,
      showSymbol: false,
      data: [...points].sort((a, b) => (a[0] < b[0] ? -1 : 1)),
      lineStyle: { width: 2 },
      areaStyle: {
        opacity: 0.16,
        color: verticalGradient(`${PALETTE[i % PALETTE.length]}66`, 'rgba(0,0,0,0)'),
      },
    })),
  }
})

const volumeOption = computed<EChartsOption>(() => {
  const rows = [...entityVolume.value].reverse()
  return {
    grid: { left: 8, right: 20, top: 10, bottom: 6, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'value' },
    yAxis: { type: 'category', data: rows.map((r) => shortId(r.id)) },
    series: [
      {
        type: 'bar',
        barWidth: '56%',
        data: rows.map((r) => r.count),
        itemStyle: {
          borderRadius: [0, 4, 4, 0],
          color: verticalGradient('rgba(34,211,238,.95)', 'rgba(34,211,238,.18)'),
        },
      },
    ],
  }
})

const qualityOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
  legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
  series: [
    {
      type: 'pie',
      radius: ['52%', '74%'],
      center: ['50%', '44%'],
      label: { show: false },
      data: issueByCode.value,
    },
  ],
}))

const qualityTotal = computed(() => {
  const v = quality.value?.summary?.total_issues
  return typeof v === 'number' ? v : (quality.value?.issues.length ?? 0)
})

async function onBuildGraph() {
  if (!selected.value || busy.value) return
  busy.value = true
  error.value = ''
  graph.value = null
  try {
    const created = await buildGraph(selected.value.dataset_version_id)
    if (!created.task) throw new Error('构图响应缺少任务，请在任务中心检查状态')
    pollTask(created.task.task_id, async () => {
      graph.value = await getGraph(selected.value!.dataset_version_id)
    })
  } catch (e: unknown) {
    busy.value = false
    error.value = (e as Error).message
  }
}

refresh()
</script>

<template>
  <section>
    <h2>数据导入与查询</h2>
    <p v-if="error" class="err">{{ error }}</p>
    <button v-if="interruptedTaskId" @click="pollTask(interruptedTaskId, interruptedOnDone)">继续查询已受理任务</button>

    <div class="panel">
      <h3>导入数据集</h3>
      <div class="row">
        <button @click="importPreset" :disabled="busy">导入 core_scenario 预置数据集</button>
      </div>
      <div class="row">
        <input v-model="uploadName" placeholder="数据集名称" />
        <input ref="fileInput" type="file" accept=".csv,.json,.jsonl,.parquet" />
        <button @click="onUpload" :disabled="busy">上传并导入</button>
      </div>
    </div>

    <div class="cols">
      <div class="col panel">
        <h3>数据集列表</h3>
        <ul class="ds-list">
          <li
            v-for="d in datasets"
            :key="d.dataset_version_id"
            :class="{ active: selected?.dataset_version_id === d.dataset_version_id }"
            @click="selectDataset(d)"
          >
            <b>{{ d.dataset_name }}</b>
            <small>{{ d.source_type }} · {{ shortId(d.dataset_version_id) }}</small>
          </li>
          <li v-if="!datasets.length" class="muted">（暂无数据集）</li>
        </ul>
      </div>

      <div class="col col-2 panel" v-if="selected">
        <h3>{{ selected.dataset_name }}</h3>

        <h4>质量报告</h4>
        <p v-if="!quality">加载中…</p>
        <p v-else>
          问题数: <b>{{ quality.summary.total_issues }}</b>
          <span v-if="quality.issues.length">（{{ Object.keys(quality.summary.by_code as Record<string, unknown>).join(', ') }}）</span>
        </p>
        <table v-if="quality?.issues.length" class="tbl">
          <tr><th>行号</th><th>问题码</th><th>详情</th></tr>
          <tr v-for="i in quality.issues" :key="i.id">
            <td>{{ i.row_number ?? '—' }}</td>
            <td>{{ i.issue_code }}</td>
            <td>{{ JSON.stringify(i.details) }}</td>
          </tr>
        </table>

        <h4>标准化 Metrics（抽样）</h4>
        <div class="row">
          <input v-model="filterEntity" placeholder="按 entity_id 过滤（如 payment-db）" />
          <button @click="loadMetrics">查询</button>
        </div>
        <p v-if="metrics">共 {{ metrics.total }} 条，展示前 {{ metrics.items.length }} 条</p>
        <table v-if="metrics?.items.length" class="tbl">
          <tr><th>时间</th><th>entity_id</th><th>metric</th><th>value</th></tr>
          <tr v-for="m in metrics.items.slice(0, 20)" :key="m.record_id">
            <td>{{ m.event_time }}</td>
            <td>{{ m.entity_id }}</td>
            <td>{{ m.metric_name }}</td>
            <td>{{ m.metric_value }}</td>
          </tr>
        </table>

        <h4>服务拓扑图</h4>
        <button @click="onBuildGraph" :disabled="busy">构建图快照</button>
        <p v-if="graph">节点 {{ graph.node_count }} / 边 {{ graph.edge_count }}</p>
      </div>
    </div>

    <!-- 量化视图：真实数据聚合，不伪造指标 -->
    <template v-if="selected">
      <div class="panel">
        <h3>量化视图</h3>
        <p class="chart-note">
          图表基于当前数据集的质量报告与标准化指标样本（接口上限 500 条）实时聚合；实体使用短 ID 展示。
        </p>
        <div class="stat-tiles">
          <div class="stat-tile">
            <div class="stat-label">数据集</div>
            <div class="stat-value">{{ datasets.length }}</div>
            <div class="stat-hint">已导入版本数</div>
          </div>
          <div class="stat-tile">
            <div class="stat-label">指标记录</div>
            <div class="stat-value">{{ metrics?.total ?? 0 }}</div>
            <div class="stat-hint">标准化 metrics 总量</div>
          </div>
          <div class="stat-tile">
            <div class="stat-label">质量问题</div>
            <div class="stat-value">{{ qualityTotal }}</div>
            <div class="stat-hint">质量报告问题总数</div>
          </div>
          <div class="stat-tile">
            <div class="stat-label">覆盖实体</div>
            <div class="stat-value">{{ entityVolume.length }}</div>
            <div class="stat-hint">当前样本中的实体数（前 8 展示）</div>
          </div>
        </div>
      </div>

      <div class="chart-grid chart-grid-2">
        <div class="panel chart-card chart-span-2">
          <div class="chart-head">
            <h4>多实体指标趋势</h4>
            <select v-model="focusMetric" class="chart-select" :disabled="!metricNames.length">
              <option v-for="n in metricNames" :key="n" :value="n">{{ n }}</option>
            </select>
          </div>
          <BaseChart
            v-if="focusMetric && entityVolume.length"
            :option="trendOption"
            :height="300"
            :loading="metricsLoading"
          />
          <div v-else class="chart-empty">暂无可绘制的指标序列</div>
        </div>

        <div class="panel chart-card">
          <h4>数据量分布（按实体）</h4>
          <BaseChart
            v-if="entityVolume.length"
            :option="volumeOption"
            :height="280"
            :loading="metricsLoading"
          />
          <div v-else class="chart-empty">暂无指标记录</div>
        </div>

        <div class="panel chart-card">
          <h4>质量问题分布</h4>
          <BaseChart v-if="issueByCode.length" :option="qualityOption" :height="280" />
          <div v-else class="chart-empty">未发现质量问题</div>
        </div>
      </div>
    </template>
  </section>
</template>

<style scoped>
.ds-list {
  list-style: none;
  padding: 0;
  margin: 0;
  max-height: 460px;
  overflow: auto;
}
.ds-list li {
  padding: 10px 12px;
  cursor: pointer;
  border-bottom: 1px solid #e5e7eb;
  display: flex;
  flex-direction: column;
  gap: 2px;
  border-radius: 6px;
}
.ds-list li:hover {
  background: #f9fafb;
}
.ds-list li.active {
  background: #eff6ff;
}
.ds-list li b {
  color: #111827;
  font-size: 14px;
}
.ds-list li small {
  color: #9ca3af;
  font-size: 12px;
}
.ds-list li.muted {
  cursor: default;
  color: #9ca3af;
}
</style>
