<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import BaseChart from '../components/BaseChart.vue'
import { verticalGradient, type EChartsOption } from '../utils/chartTheme'
import {
  getEntities,
  getMetrics,
  getQuality,
  listDatasets,
  type DatasetVersion,
  type EntityMappingList,
  type MetricList,
  type QualityReport,
} from '../api/datasets'
import { shortId } from '../utils/format'

const datasets = ref<DatasetVersion[]>([])
const selectedId = ref<string>('')

const quality = ref<QualityReport | null>(null)
const metrics = ref<MetricList | null>(null)
const entities = ref<EntityMappingList | null>(null)

const loading = ref(false)
const loadingQuality = ref(false)
const loadingMetrics = ref(false)
const loadingEntities = ref(false)
const error = ref('')
let datasetRequest = 0

async function loadAll() {
  loading.value = true
  error.value = ''
  try {
    const list = await listDatasets()
    datasets.value = list.items
    if (!selectedId.value && list.items.length) {
      selectedId.value = list.items[0].dataset_version_id
    }
  } catch (e: unknown) {
    error.value = (e as Error).message
  } finally {
    loading.value = false
  }
}

async function loadDataset(id: string) {
  // 清空或切回同一数据集也会使早先发出的请求失效。
  const request = ++datasetRequest
  // 切换数据集时先清空，避免闪现上一个数据集的内容
  quality.value = null
  metrics.value = null
  entities.value = null
  error.value = ''
  loadingQuality.value = Boolean(id)
  loadingMetrics.value = Boolean(id)
  loadingEntities.value = Boolean(id)
  if (!id) return

  // 三块并行加载，单块失败不影响其他块（allSettled，永不抛未处理异常）
  const settled = await Promise.allSettled([
    getQuality(id),
    getMetrics(id, { limit: 50 }),
    getEntities(id),
  ])
  if (request !== datasetRequest) return
  loadingQuality.value = false
  loadingMetrics.value = false
  loadingEntities.value = false

  const [q, m, ent] = settled
  quality.value = q.status === 'fulfilled' ? q.value : null
  metrics.value = m.status === 'fulfilled' ? m.value : null
  entities.value = ent.status === 'fulfilled' ? ent.value : null

  const errs = settled
    .filter((s): s is PromiseRejectedResult => s.status === 'rejected')
    .map((s) => (s.reason as Error)?.message || String(s.reason))
  error.value = errs.length ? errs.join('；') : ''
}

function onSelectDataset() {
  void loadDataset(selectedId.value)
}

onMounted(async () => {
  await loadAll()
  if (selectedId.value) await loadDataset(selectedId.value)
})

// ---------- 展示辅助函数 ----------
function disposition(summary: Record<string, unknown> | null | undefined): string {
  const v = summary?.disposition
  return typeof v === 'string' ? v : 'UNKNOWN'
}

function dispositionTone(d: string): string {
  if (d === 'OK') return 'green'
  if (d === 'PARTIAL') return 'amber'
  if (d === 'BLOCKED') return 'red'
  return 'gray'
}

function statusTone(s: string | null | undefined): string {
  const v = (s || '').toUpperCase()
  if (v === 'OK' || v === 'PASS' || v === 'PASSED') return 'green'
  if (v === 'BLOCKED' || v === 'FAIL' || v === 'FAILED') return 'red'
  if (v === 'PARTIAL' || v === 'WARN' || v === 'WARNING') return 'amber'
  return 'gray'
}

function severityTone(s: string | null | undefined): string {
  const v = (s || '').toUpperCase()
  if (v === 'ERROR' || v === 'HIGH') return 'red'
  if (v === 'WARNING' || v === 'WARN' || v === 'MEDIUM') return 'amber'
  if (v === 'LOW') return 'blue'
  return 'gray'
}

function fmt(v: unknown): string {
  return v === null || v === undefined || v === '' ? '—' : String(v)
}

function fmtDetails(v: Record<string, unknown> | null): string {
  if (!v || typeof v !== 'object' || Object.keys(v).length === 0) return '—'
  try {
    return JSON.stringify(v, null, 2)
  } catch {
    return '—'
  }
}

function byCodeText(summary: Record<string, unknown> | null | undefined): string {
  const bc = summary?.by_code
  if (!bc || typeof bc !== 'object') return '—'
  const entries = Object.entries(bc as Record<string, unknown>)
  return entries.length ? entries.map(([k, val]) => `${k}: ${val}`).join(', ') : '—'
}

function totalIssues(summary: Record<string, unknown> | null | undefined): number {
  const v = summary?.total_issues
  return typeof v === 'number' ? v : 0
}

function metricValue(v: number | null | undefined): string {
  return v === null || v === undefined ? '—' : String(v)
}

// ---------- 量化视图：基于质量报告聚合 ----------
const issueByCode = computed(() => {
  const counts = new Map<string, number>()
  for (const i of quality.value?.issues ?? []) {
    counts.set(i.issue_code, (counts.get(i.issue_code) ?? 0) + 1)
  }
  return [...counts.entries()]
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value)
})

const batchByStatus = computed(() => {
  const counts = new Map<string, number>()
  for (const b of quality.value?.batches ?? []) {
    const key = b.quality_status || 'UNKNOWN'
    counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  return [...counts.entries()].map(([name, value]) => ({ name, value }))
})

const totalRecords = computed(() =>
  (quality.value?.batches ?? []).reduce((sum, b) => sum + (b.record_count || 0), 0),
)

const issueOption = computed<EChartsOption>(() => ({
  grid: { left: 8, right: 16, top: 16, bottom: 8, containLabel: true },
  tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
  xAxis: {
    type: 'category',
    data: issueByCode.value.map((i) => i.name),
    axisLabel: { interval: 0, rotate: issueByCode.value.length > 5 ? 30 : 0, fontSize: 11 },
  },
  yAxis: { type: 'value', minInterval: 1 },
  series: [
    {
      type: 'bar',
      barMaxWidth: 40,
      data: issueByCode.value.map((i) => i.value),
      itemStyle: {
        borderRadius: [4, 4, 0, 0],
        color: verticalGradient('rgba(251,113,133,.95)', 'rgba(251,113,133,.15)'),
      },
    },
  ],
}))

const batchOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
  legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
  series: [
    {
      type: 'pie',
      radius: ['50%', '72%'],
      center: ['50%', '44%'],
      label: { show: false },
      data: batchByStatus.value,
    },
  ],
}))
</script>

<template>
  <section>
    <h2 class="page-title">数据处理</h2>
    <p class="page-sub">选择数据集，查看数据质量报告、标准化指标样本与实体映射（external ↔ internal）。</p>

    <div v-if="error" class="panel"><p class="err">{{ error }}</p></div>

    <div class="panel selector-panel">
      <div class="panel-head">
        <h3>选择数据集</h3>
        <span v-if="loading" class="muted tip">加载中…</span>
      </div>
      <div class="row">
        <label>
          数据集
          <select v-model="selectedId" @change="onSelectDataset" :disabled="loading">
            <option value="">— 请选择 —</option>
            <option v-for="d in datasets" :key="d.dataset_version_id" :value="d.dataset_version_id">
              {{ d.dataset_name }} ({{ shortId(d.dataset_version_id) }})
            </option>
          </select>
        </label>
        <span v-if="!loading && !datasets.length" class="muted">暂无数据集，请先在「数据管理」页导入。</span>
      </div>
    </div>

    <template v-if="selectedId">
      <!-- 1. 数据质量报告 -->
      <div class="panel">
        <div class="panel-head">
          <h3>数据质量报告</h3>
          <span v-if="loadingQuality" class="muted tip">加载中…</span>
          <span
            v-else-if="quality"
            :class="['badge', 'badge-' + dispositionTone(disposition(quality.summary))]"
          >
            {{ disposition(quality.summary) }}
          </span>
        </div>

        <template v-if="quality">
          <div class="kv"><span class="k">处置结论</span>
            <span :class="['badge', 'badge-' + dispositionTone(disposition(quality.summary))]">{{ disposition(quality.summary) }}</span>
          </div>
          <div class="kv"><span class="k">问题总数</span><span>{{ totalIssues(quality.summary) }}</span></div>
          <div class="kv"><span class="k">问题分布</span><span class="mono">{{ byCodeText(quality.summary) }}</span></div>
          <div class="kv"><span class="k">批次数</span><span>{{ quality.batches.length }}</span></div>

          <h4>批次列表</h4>
          <div v-if="quality.batches.length" class="data-scroll" role="region" aria-label="批次列表" tabindex="0">
            <table class="tbl">
              <thead>
                <tr>
                  <th>批次 ID</th>
                  <th>文件</th>
                  <th>格式</th>
                  <th>记录数</th>
                  <th>质量状态</th>
                  <th>质量摘要</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="b in quality.batches" :key="b.batch_id">
                  <td class="mono" :title="b.batch_id">{{ shortId(b.batch_id) }}</td>
                  <td class="file-name">{{ fmt(b.file_name) }}</td>
                  <td>{{ fmt(b.format) }}</td>
                  <td>{{ b.record_count }}</td>
                  <td>
                    <span :class="['badge', 'badge-' + statusTone(b.quality_status)]">{{ fmt(b.quality_status) }}</span>
                  </td>
                  <td class="batch-summary">
                    <details v-if="b.quality_summary && Object.keys(b.quality_summary).length">
                      <summary>
                        <template v-if="b.quality_summary.valid != null && b.quality_summary.total != null">
                          有效 {{ b.quality_summary.valid }} / {{ b.quality_summary.total }} 条
                        </template>
                        <template v-else>查看摘要</template>
                      </summary>
                      <pre class="mono">{{ fmtDetails(b.quality_summary) }}</pre>
                    </details>
                    <span v-else class="muted">—</span>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else class="muted">暂无批次记录。</p>

          <h4>质量问题明细</h4>
          <div v-if="quality.issues.length" class="data-scroll" role="region" aria-label="质量问题明细" tabindex="0">
            <table class="tbl">
              <thead>
                <tr>
                  <th>行号</th>
                  <th>问题码</th>
                  <th>严重度</th>
                  <th>消息</th>
                  <th>详情</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="i in quality.issues" :key="i.id">
                  <td>{{ fmt(i.row_number) }}</td>
                  <td class="mono">{{ i.issue_code }}</td>
                  <td>
                    <span :class="['badge', 'badge-' + severityTone(i.severity)]">{{ fmt(i.severity) }}</span>
                  </td>
                  <td>{{ fmt(i.message) }}</td>
                  <td class="issue-details mono">{{ fmtDetails(i.details) }}</td>
                </tr>
              </tbody>
            </table>
          </div>
          <p v-else class="muted">未发现质量问题。</p>
        </template>
        <p v-else-if="!loadingQuality" class="muted">暂无质量报告。</p>
      </div>

      <!-- 1.5 量化视图 -->
      <template v-if="quality">
        <div class="panel">
          <h3>量化视图</h3>
          <p class="chart-note">基于当前数据集的质量报告聚合：问题码分布、批次处置分布与处理规模。</p>
          <div class="stat-tiles">
            <div class="stat-tile">
              <div class="stat-label">问题总数</div>
              <div class="stat-value">{{ totalIssues(quality.summary) }}</div>
              <div class="stat-hint">质量问题明细条数</div>
            </div>
            <div class="stat-tile">
              <div class="stat-label">批次数</div>
              <div class="stat-value">{{ quality.batches.length }}</div>
              <div class="stat-hint">已登记的数据批次</div>
            </div>
            <div class="stat-tile">
              <div class="stat-label">记录总数</div>
              <div class="stat-value">{{ totalRecords }}</div>
              <div class="stat-hint">所有批次 record_count 之和</div>
            </div>
            <div class="stat-tile">
              <div class="stat-label">处置结论</div>
              <div class="stat-value" style="font-size: 18px">{{ disposition(quality.summary) }}</div>
              <div class="stat-hint">数据集级质量处置</div>
            </div>
          </div>
        </div>

        <div class="chart-grid chart-grid-2">
          <div class="panel chart-card">
            <h4>质量问题按问题码分布</h4>
            <BaseChart v-if="issueByCode.length" :option="issueOption" :height="260" />
            <div v-else class="chart-empty">未发现质量问题</div>
          </div>
          <div class="panel chart-card">
            <h4>批次处置分布</h4>
            <BaseChart v-if="batchByStatus.length" :option="batchOption" :height="260" />
            <div v-else class="chart-empty">暂无批次记录</div>
          </div>
        </div>
      </template>

      <!-- 2. 标准化指标样本 -->
      <div class="panel">
        <div class="panel-head">
          <h3>标准化指标样本</h3>
          <span v-if="loadingMetrics" class="muted tip">加载中…</span>
          <span v-else-if="metrics" class="muted tip">
            共 {{ metrics.total }} 条，展示前 {{ metrics.items.length }} 条（limit=50）
          </span>
        </div>
        <div v-if="metrics?.items.length" class="data-scroll" role="region" aria-label="标准化指标样本" tabindex="0">
          <table class="tbl">
            <thead>
              <tr>
                <th>时间</th>
                <th>entity_id</th>
                <th>指标</th>
                <th>值</th>
                <th>单位</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="m in metrics.items" :key="m.record_id">
                <td class="mono">{{ m.event_time }}</td>
                <td class="mono" :title="m.entity_id">{{ shortId(m.entity_id) }}</td>
                <td>{{ m.metric_name }}</td>
                <td class="mono">{{ metricValue(m.metric_value) }}</td>
                <td class="muted">{{ fmt(m.metric_unit) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else-if="!loadingMetrics" class="muted">暂无标准化指标记录。</p>
      </div>

      <!-- 3. 实体映射 -->
      <div class="panel">
        <div class="panel-head">
          <h3>实体映射</h3>
          <span v-if="loadingEntities" class="muted tip">加载中…</span>
          <span v-else-if="entities" class="muted tip">共 {{ entities.total }} 条</span>
        </div>
        <div v-if="entities?.items.length" class="data-scroll" role="region" aria-label="实体映射" tabindex="0">
          <table class="tbl">
            <thead>
              <tr>
                <th>外部标识 external_entity_id</th>
                <th>内部 ID entity_id</th>
                <th>实体类型</th>
                <th>来源 source_id</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="e in entities.items" :key="e.entity_id">
                <td class="mono" :title="e.external_entity_id">{{ e.external_entity_id }}</td>
                <td class="mono" :title="e.entity_id">{{ shortId(e.entity_id) }}</td>
                <td>
                  <span v-if="e.entity_type" class="badge badge-blue">{{ e.entity_type }}</span>
                  <span v-else class="muted">—</span>
                </td>
                <td class="mono muted" :title="e.source_id">{{ shortId(e.source_id) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-else-if="!loadingEntities" class="muted">暂无实体映射记录。</p>
      </div>
    </template>

    <div v-else class="panel"><p class="muted">请先选择一个数据集。</p></div>
  </section>
</template>

<style scoped>
.page-title { margin: 0 0 4px; font-size: 22px; font-weight: 700; color: #111827; }
.page-sub { margin: 0 0 18px; font-size: 13px; color: #6b7280; }
.panel-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.panel-head h3 { margin: 0; }
.panel h3 { border-left: 3px solid #2563eb; padding-left: 10px; }
.tip { font-size: 12px; }
.selector-panel { margin-top: 0; }
.selector-panel label { display: flex; align-items: center; gap: 8px; min-width: 0; margin-right: 0; white-space: nowrap; }
.selector-panel select { min-width: 0; margin-left: 0; }
.data-scroll { max-width: 100%; overflow-x: auto; }
.data-scroll:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: 2px; }
.file-name, .kv .mono, .err { overflow-wrap: anywhere; }
.batch-summary { min-width: 9rem; }
.batch-summary summary { color: var(--accent-cyan); cursor: pointer; }
.batch-summary pre, .issue-details { white-space: pre-wrap; overflow-wrap: anywhere; line-height: 1.5; }
.batch-summary pre { margin: 8px 0 0; padding: 8px; }
@media (max-width: 760px) {
  .tbl th, .tbl td { padding: 8px 6px; }
}
</style>
