<script setup lang="ts">
/**
 * 全域态势总览大屏：单页聚合数据资产、检测评价、异常热力与根因候选。
 * 数据全部来自后端真实聚合接口，每 30s 自动刷新一次。
 */
import { computed, onMounted, onUnmounted, ref } from 'vue'
import BaseChart from '../components/BaseChart.vue'
import { verticalGradient, type EChartsOption } from '../utils/chartTheme'
import { getOverviewSummary, type OverviewKpi, type OverviewSummary } from '../api/overview'
import { getRunHeatmap, getRunResults, type DetectionHeatmap } from '../api/detection'
import { getRun as getCorrelationRun, type CorrelationRunDetail } from '../api/correlation'
import { listDatasets, type DatasetVersion } from '../api/datasets'
import { shortId } from '../utils/format'
import { evaluationNote } from '../utils/evaluation'

const REFRESH_SECONDS = 30

const summary = ref<OverviewSummary | null>(null)
const datasets = ref<DatasetVersion[]>([])
const selectedDataset = ref('')
const heatmap = ref<DetectionHeatmap | null>(null)
const detResults = ref<{ predicted_label: string | null }[] | null>(null)
const corrDetail = ref<CorrelationRunDetail | null>(null)

const loading = ref(false)
const error = ref('')
const updatedAt = ref<Date | null>(null)
const countdown = ref(REFRESH_SECONDS)
let ticker: number | null = null
let loadToken = 0

const datasetLabel = computed(() => {
  const d = summary.value?.dataset
  return d ? `${d.dataset_name} · ${shortId(d.dataset_version_id)}` : '暂无数据集'
})

// ---------- KPI ----------
function fmtKpi(k: OverviewKpi): string {
  if (k.value === null || k.value === undefined) return '—'
  if (k.unit === 'ratio') return `${(k.value * 100).toFixed(1)}%`
  if (k.unit === 'score') return k.value.toFixed(4)
  if (k.unit === 'rank') return `#${k.value}`
  return String(k.value)
}

function kpiTone(k: OverviewKpi): string {
  if (k.value === null || k.value === undefined) return 'kpi-null'
  if (k.key === 'root_cause_rank') return k.value === 1 ? 'kpi-good' : 'kpi-warn'
  if (k.unit === 'score') return k.value >= 0.8 ? 'kpi-good' : k.value >= 0.5 ? 'kpi-warn' : 'kpi-bad'
  return 'kpi-cyan'
}

// ---------- 图表：数据资产规模 ----------
const COUNT_ROWS: { key: string; label: string }[] = [
  { key: 'metrics', label: '指标记录' },
  { key: 'logs', label: '日志' },
  { key: 'spans', label: 'Trace Span' },
  { key: 'events', label: '事件' },
  { key: 'entities', label: '实体' },
  { key: 'knowledge_documents', label: '知识文档（全局）' },
  { key: 'quality_issues', label: '质量问题（全局）' },
]

const assetOption = computed<EChartsOption>(() => {
  const counts = summary.value?.counts ?? {}
  const rows = [...COUNT_ROWS].reverse()
  return {
    grid: { left: 8, right: 46, top: 10, bottom: 8, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'value' },
    yAxis: { type: 'category', data: rows.map((r) => r.label), axisLabel: { fontSize: 11 } },
    series: [
      {
        type: 'bar',
        barMaxWidth: 18,
        data: rows.map((r) => counts[r.key] ?? '-'),
        itemStyle: {
          borderRadius: [0, 4, 4, 0],
          color: verticalGradient('rgba(34,211,238,.95)', 'rgba(168,85,247,.25)'),
        },
        label: { show: true, position: 'right', color: '#a8b3c7', fontSize: 11 },
      },
    ],
  }
})

// ---------- 图表：检测标签构成 ----------
const labelCounts = computed(() => {
  if (!detResults.value) return []
  let anomalous = 0
  let normal = 0
  for (const r of detResults.value) {
    if (r.predicted_label === 'ANOMALOUS') anomalous++
    else if (r.predicted_label === 'NORMAL') normal++
  }
  return [
    { name: '异常', value: anomalous, itemStyle: { color: '#fb7185' } },
    { name: '正常', value: normal, itemStyle: { color: '#22d3ee' } },
    { name: '未判定', value: detResults.value.length - anomalous - normal, itemStyle: { color: '#94a3b8' } },
  ].filter((d) => d.value > 0)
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
      itemStyle: { borderColor: '#080d19', borderWidth: 2 },
      data: labelCounts.value,
    },
  ],
}))

// ---------- 图表：检测评价 ----------
const detMetrics = computed(() => summary.value?.detection_evaluation?.metrics ?? null)

const evalRows = computed(() => {
  const m = detMetrics.value
  if (!m) return []
  const rows: { label: string; value: number | null }[] = [
    { label: 'Precision', value: typeof m.precision === 'number' ? m.precision : null },
    { label: 'Recall', value: typeof m.recall === 'number' ? m.recall : null },
    { label: 'F1', value: typeof m.f1 === 'number' ? m.f1 : null },
    { label: 'AUC-ROC', value: typeof m.auc_roc === 'number' ? m.auc_roc : null },
  ]
  return rows.filter((row): row is { label: string; value: number } => Number.isFinite(row.value))
})

const evalOption = computed<EChartsOption>(() => ({
  grid: { left: 8, right: 46, top: 10, bottom: 8, containLabel: true },
  tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' }, valueFormatter: (v: unknown) => `${Number(v).toFixed(4)}` },
  xAxis: { type: 'value', max: 1, axisLabel: { formatter: (v: number) => `${(v * 100).toFixed(0)}%` } },
  yAxis: {
    type: 'category',
    data: [...evalRows.value].reverse().map((r) => r.label),
    axisLabel: { fontSize: 11 },
  },
  series: [
    {
      type: 'bar',
      barMaxWidth: 18,
      data: [...evalRows.value].reverse().map((r) => r.value),
      itemStyle: {
        borderRadius: [0, 4, 4, 0],
        color: verticalGradient('rgba(52,211,153,.95)', 'rgba(34,211,238,.2)'),
      },
      label: {
        show: true,
        position: 'right',
        color: '#a8b3c7',
        fontSize: 11,
        formatter: (p: { value?: unknown }) =>
          typeof p.value === 'number' ? p.value.toFixed(4) : '—',
      },
    },
  ],
}))

// ---------- 图表：主体 × 时间异常热力 ----------
const heatmapOption = computed<EChartsOption>(() => {
  const h = heatmap.value
  if (!h || !h.entities.length || !h.times.length) return {}
  let max = 0
  for (const row of h.values) {
    for (const v of row) {
      if (typeof v === 'number' && v > max) max = v
    }
  }
  const data: { value: [number, number, number | null] }[] = []
  h.entities.forEach((_, i) => {
    h.times.forEach((__, j) => {
      data.push({ value: [j, i, h.values[i]?.[j] ?? null] })
    })
  })
  return {
    grid: { left: 8, right: 12, top: 10, bottom: 38, containLabel: true },
    tooltip: {
      formatter: (params: unknown) => {
        const p = params as { value: [number, number, number | null] }
        const [x, y, v] = p.value
        return `${h.entities[y] ?? ''}<br/>${(h.times[x] ?? '').replace('T', ' ').slice(0, 16)}<br/>异常分数 ${
          v === null ? '—' : v.toFixed(4)
        }`
      },
    },
    xAxis: {
      type: 'category',
      data: h.times.map((t) => t.slice(11, 16)),
      axisLabel: { fontSize: 10, interval: Math.max(0, Math.floor(h.times.length / 10) - 1) },
    },
    yAxis: { type: 'category', data: h.entities, axisLabel: { fontSize: 11 } },
    visualMap: {
      min: 0,
      max: max > 0 ? max : 1,
      calculable: false,
      orient: 'horizontal',
      left: 'center',
      bottom: 0,
      itemWidth: 10,
      itemHeight: 90,
      textStyle: { color: '#8ea0bd', fontSize: 10 },
      inRange: { color: ['#0b1220', '#1e3a8a', '#22d3ee', '#a855f7', '#fb7185'] },
    },
    series: [
      {
        type: 'heatmap',
        data,
        itemStyle: { borderColor: 'rgba(5,7,15,.6)', borderWidth: 1 },
        emphasis: { itemStyle: { borderColor: '#e6edf7', borderWidth: 1 } },
      },
    ],
  }
})

// ---------- 图表：根因候选 Top5 ----------
const rootCandidates = computed(() => (corrDetail.value?.candidates ?? []).slice(0, 5))

const rootCauseOption = computed<EChartsOption>(() => {
  const rows = [...rootCandidates.value].sort((a, b) => b.rank - a.rank)
  return {
    grid: { left: 8, right: 46, top: 10, bottom: 8, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'value' },
    yAxis: {
      type: 'category',
      data: rows.map((r) => `#${r.rank} ${r.entity_name || shortId(r.entity_id)}`),
      axisLabel: { fontSize: 11 },
    },
    series: [
      {
        type: 'bar',
        barMaxWidth: 18,
        data: rows.map((r) => ({
          value: r.score,
          itemStyle: {
            borderRadius: [0, 4, 4, 0],
            color:
              r.rank === 1
                ? verticalGradient('rgba(52,211,153,.95)', 'rgba(52,211,153,.2)')
                : verticalGradient('rgba(34,211,238,.85)', 'rgba(34,211,238,.15)'),
          },
        })),
        label: { show: true, position: 'right', color: '#a8b3c7', fontSize: 11 },
      },
    ],
  }
})

// ---------- 最新运行 ----------
const latestRows = computed(() => {
  const latest = summary.value?.latest
  if (!latest) return []
  return [
    { label: '检测运行', page: 'detection', id: latest.detection?.detection_run_id ?? null, at: latest.detection?.started_at ?? latest.detection?.finished_at ?? null, extra: latest.detection?.detector_key ?? null },
    { label: '关联运行', page: 'correlation', id: latest.correlation?.correlation_run_id ?? null, at: latest.correlation?.created_at ?? null, extra: latest.correlation?.result_summary?.candidates != null ? `候选 ${latest.correlation.result_summary.candidates}` : null },
    { label: '诊断运行', page: 'diagnosis', id: latest.diagnosis?.diagnosis_run_id ?? null, at: latest.diagnosis?.created_at ?? null, extra: latest.diagnosis?.status ?? null },
  ]
})

function fmtTime(v: string | null): string {
  if (!v) return '—'
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString()
}

// ---------- 加载 ----------
async function loadAll(silent = false) {
  if (silent && loading.value) return
  const token = ++loadToken
  const datasetId = selectedDataset.value
  loading.value = true
  if (!silent) error.value = ''
  try {
    const s = await getOverviewSummary(datasetId || undefined)
    if (token !== loadToken) return
    if (datasetId && s.dataset?.dataset_version_id !== datasetId) {
      throw new Error('找不到所选数据集，请重新选择。')
    }
    const detRunId = s.latest.detection?.detection_run_id
    const corrRunId = s.latest.correlation?.correlation_run_id
    const [heat, results, corr] = await Promise.all([
      detRunId ? getRunHeatmap(detRunId).catch(() => null) : Promise.resolve(null),
      detRunId ? getRunResults(detRunId).catch(() => null) : Promise.resolve(null),
      corrRunId ? getCorrelationRun(corrRunId).catch(() => null) : Promise.resolve(null),
    ])
    if (token !== loadToken) return
    // 汇总和明细一起更新，避免同一屏同时展示两次运行。
    summary.value = s
    heatmap.value = heat
    detResults.value = results?.items ?? null
    corrDetail.value = corr
    error.value = ''
    updatedAt.value = new Date()
  } catch (e: unknown) {
    if (token === loadToken) error.value = (e as Error).message
  } finally {
    if (token === loadToken) {
      countdown.value = REFRESH_SECONDS
      loading.value = false
    }
  }
}

async function loadDatasets() {
  try {
    const resp = await listDatasets()
    datasets.value = resp.items
  } catch {
    datasets.value = []
  }
}

function onDatasetChange() {
  summary.value = null
  heatmap.value = null
  detResults.value = null
  corrDetail.value = null
  updatedAt.value = null
  void loadAll()
}

function startTicker() {
  stopTicker()
  countdown.value = REFRESH_SECONDS
  ticker = window.setInterval(() => {
    if (loading.value) return
    countdown.value -= 1
    if (countdown.value <= 0) {
      void loadAll(true)
    }
  }, 1000)
}

function stopTicker() {
  if (ticker !== null) {
    clearInterval(ticker)
    ticker = null
  }
}

onMounted(() => {
  void loadDatasets()
  void loadAll()
  startTicker()
})

onUnmounted(() => {
  ++loadToken
  stopTicker()
})
</script>

<template>
  <section class="overview">
    <!-- 头部 -->
    <header class="ov-hero">
      <div class="ov-title">
        <span class="ov-badge">AIOPS · LIVE</span>
        <h2>全域态势总览</h2>
        <p class="ov-sub">数据资产 → 异常检测 → 根因关联 → 智能诊断 全链路实时聚合</p>
      </div>
      <div class="ov-controls">
        <label class="ov-select">
          <span>数据集</span>
          <select v-model="selectedDataset" @change="onDatasetChange" :disabled="loading">
            <option value="">最新数据集</option>
            <option v-for="d in datasets" :key="d.dataset_version_id" :value="d.dataset_version_id">
              {{ d.dataset_name }} · {{ shortId(d.dataset_version_id) }}
            </option>
          </select>
        </label>
        <button class="btn-link" @click="loadAll()" :disabled="loading">
          {{ loading ? '刷新中…' : '立即刷新' }}
        </button>
        <div class="ov-clock">
          <span class="ov-clock-dot"></span>
          <span>{{ loading ? '刷新中…' : countdown + 's 后刷新' }}</span>
        </div>
      </div>
    </header>

    <p v-if="error" class="err">{{ error }}</p>

    <!-- KPI 带 -->
    <div class="kpi-strip">
      <div v-for="k in summary?.kpis ?? []" :key="k.key" class="kpi-tile">
        <div class="kpi-label">{{ k.label }}</div>
        <div class="kpi-value" :class="kpiTone(k)">{{ fmtKpi(k) }}</div>
        <div class="kpi-hint">{{ k.hint || '—' }}</div>
      </div>
      <div v-if="!summary" class="kpi-tile kpi-skeleton">{{ loading ? '加载中…' : '暂无总览数据' }}</div>
    </div>

    <!-- 图表网格 -->
    <div v-if="summary" class="screen-grid">
      <div class="hud-card span-4">
        <div class="hud-head">
          <h3>数据资产规模</h3>
          <span class="hud-tag">{{ datasetLabel }}</span>
        </div>
        <BaseChart :option="assetOption" :height="250" :loading="loading" />
      </div>

      <div class="hud-card span-3">
        <div class="hud-head">
          <h3>检测标签构成</h3>
          <span v-if="detResults" class="hud-tag">{{ detResults.length }} 条结果</span>
        </div>
        <BaseChart v-if="labelCounts.length" :option="labelOption" :height="250" />
        <div v-else class="chart-empty">{{ summary.latest.detection && !detResults ? '检测结果加载失败' : '暂无检测结果' }}</div>
      </div>

      <div class="hud-card span-5">
        <div class="hud-head">
          <h3>检测离线评价</h3>
          <span class="hud-tag">{{ summary.detection_evaluation ? '已评价' : summary.latest.detection ? '待评价' : '暂无检测运行' }}</span>
        </div>
        <BaseChart v-if="evalRows.length" :option="evalOption" :height="250" />
        <div v-else-if="summary.detection_evaluation" class="chart-empty">本次评价未提供可展示的分数</div>
        <div v-else class="chart-empty">{{ summary.latest.detection ? '该运行尚未写入离线评价' : '暂无检测运行' }}</div>
        <p v-if="detMetrics" class="hud-note">{{ evaluationNote(detMetrics) }}</p>
      </div>

      <div class="hud-card span-7">
        <div class="hud-head">
          <h3>异常主体 × 时间热力</h3>
          <span class="hud-tag">最新检测运行</span>
        </div>
        <BaseChart
          v-if="heatmap && heatmap.entities.length"
          :option="heatmapOption"
          :height="300"
          :loading="loading"
        />
        <div v-else class="chart-empty">{{ summary.latest.detection && !heatmap ? '异常分数矩阵加载失败' : '暂无可用的异常分数矩阵' }}</div>
      </div>

      <div class="hud-card span-5">
        <div class="hud-head">
          <h3>根因候选 Top5</h3>
          <span class="hud-tag">{{ summary.latest.correlation ? '最新关联运行' : '暂无关联运行' }}</span>
        </div>
        <BaseChart v-if="rootCandidates.length" :option="rootCauseOption" :height="300" />
        <div v-else class="chart-empty">{{ summary.latest.correlation && !corrDetail ? '根因候选加载失败' : '暂无根因候选' }}</div>
      </div>
    </div>

    <!-- 最新运行 -->
    <div v-if="summary" class="hud-card">
      <div class="hud-head">
        <h3>各阶段最新运行</h3>
        <span class="hud-tag">{{ updatedAt ? '更新于 ' + updatedAt.toLocaleTimeString() : '—' }}</span>
      </div>
      <div class="run-strip">
        <div v-for="r in latestRows" :key="r.label" class="run-chip">
          <div class="run-chip-label">
            {{ r.label }}
            <RouterLink v-if="r.id" :to="{ name: r.page, query: { run: r.id } }" :aria-label="'查看' + r.label + '详情'">查看详情 →</RouterLink>
          </div>
          <div class="run-chip-id mono" :title="r.id ?? undefined">{{ r.id ? shortId(r.id) : '—' }}</div>
          <div class="run-chip-meta">
            <span>{{ r.extra || '—' }}</span>
            <span class="muted">{{ fmtTime(r.at) }}</span>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.overview {
  padding-bottom: 8px;
}

/* 头部 */
.ov-hero {
  display: flex;
  justify-content: space-between;
  align-items: flex-end;
  gap: 24px;
  padding: 8px 4px 18px;
  border-bottom: 1px solid rgba(34, 211, 238, 0.18);
}
.ov-badge {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 11px;
  letter-spacing: 1.6px;
  color: #67e8f9;
  background: rgba(34, 211, 238, 0.12);
  border: 1px solid rgba(34, 211, 238, 0.3);
}
.ov-title h2 {
  margin: 10px 0 4px;
  font-size: 28px;
  letter-spacing: 4px;
  color: #e6edf7;
  text-shadow: 0 0 26px rgba(34, 211, 238, 0.35);
}
.ov-sub {
  margin: 0;
  font-size: 13px;
  color: #8ea0bd;
  letter-spacing: 0.6px;
}
.ov-controls {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.ov-select {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: #8ea0bd;
}
.ov-select select {
  padding: 7px 10px;
  border-radius: 8px;
  border: 1px solid rgba(148, 163, 184, 0.24);
  background: rgba(5, 10, 20, 0.72);
  color: #e6edf7;
  font-size: 13px;
}
.ov-clock {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #8ea0bd;
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid rgba(148, 163, 184, 0.18);
  background: rgba(5, 10, 20, 0.5);
}
.ov-clock-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #34d399;
  box-shadow: 0 0 10px rgba(52, 211, 153, 0.9);
  animation: blink 1.8s ease-in-out infinite;
}
@keyframes blink {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.25;
  }
}

/* KPI 带 */
.kpi-strip {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
  margin-top: 18px;
}
.kpi-tile {
  position: relative;
  padding: 14px 16px 12px;
  border-radius: 12px;
  background: linear-gradient(160deg, rgba(16, 26, 46, 0.9), rgba(8, 13, 25, 0.86));
  border: 1px solid rgba(34, 211, 238, 0.16);
  overflow: hidden;
}
.kpi-tile::after {
  content: '';
  position: absolute;
  inset: auto 0 0 0;
  height: 2px;
  background: linear-gradient(90deg, transparent, rgba(34, 211, 238, 0.7), transparent);
  opacity: 0.7;
}
.kpi-label {
  font-size: 12px;
  letter-spacing: 0.6px;
  color: #8ea0bd;
}
.kpi-value {
  margin-top: 8px;
  font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
  font-size: 26px;
  font-weight: 700;
  line-height: 1.1;
  text-shadow: 0 0 22px rgba(34, 211, 238, 0.35);
}
.kpi-hint {
  margin-top: 6px;
  font-size: 11px;
  color: #6b7890;
}
.kpi-cyan {
  color: #67e8f9;
}
.kpi-good {
  color: #6ee7b7;
  text-shadow: 0 0 22px rgba(52, 211, 153, 0.4);
}
.kpi-warn {
  color: #fcd34d;
  text-shadow: 0 0 22px rgba(251, 191, 36, 0.35);
}
.kpi-bad {
  color: #fda4af;
  text-shadow: 0 0 22px rgba(251, 113, 133, 0.4);
}
.kpi-null {
  color: #52627d;
  text-shadow: none;
}
.kpi-skeleton {
  display: flex;
  align-items: center;
  justify-content: center;
  color: #6b7890;
  font-size: 13px;
  min-height: 96px;
}

/* 大屏网格 */
.screen-grid {
  display: grid;
  grid-template-columns: repeat(12, minmax(0, 1fr));
  gap: 16px;
  margin-top: 16px;
}
.span-3 {
  grid-column: span 3;
}
.span-4 {
  grid-column: span 4;
}
.span-5 {
  grid-column: span 5;
}
.span-7 {
  grid-column: span 7;
}
.hud-card {
  position: relative;
  margin-top: 0;
  padding: 14px 16px;
  border-radius: 12px;
  background: linear-gradient(160deg, rgba(16, 26, 46, 0.9), rgba(8, 13, 25, 0.86));
  border: 1px solid rgba(34, 211, 238, 0.16);
  box-shadow:
    inset 0 1px 0 rgba(255, 255, 255, 0.04),
    0 22px 44px -30px rgba(0, 0, 0, 0.95);
  backdrop-filter: blur(10px);
  min-width: 0;
}
.hud-card::before,
.hud-card::after {
  content: '';
  position: absolute;
  width: 14px;
  height: 14px;
  border-color: rgba(34, 211, 238, 0.55);
  border-style: solid;
  pointer-events: none;
}
.hud-card::before {
  top: -1px;
  left: -1px;
  border-width: 1px 0 0 1px;
  border-top-left-radius: 12px;
}
.hud-card::after {
  right: -1px;
  bottom: -1px;
  border-width: 0 1px 1px 0;
  border-bottom-right-radius: 12px;
}
.hud-card + .hud-card,
.screen-grid + .hud-card {
  margin-top: 16px;
}
.hud-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 6px;
}
.hud-head h3 {
  margin: 0;
  font-size: 15px;
  color: #e6edf7;
  padding-left: 10px;
  border-left: 3px solid rgba(34, 211, 238, 0.8);
}
.hud-tag {
  font-size: 11px;
  color: #8ea0bd;
  padding: 2px 9px;
  border-radius: 999px;
  background: rgba(148, 163, 184, 0.1);
  border: 1px solid rgba(148, 163, 184, 0.16);
  white-space: nowrap;
  max-width: 240px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.hud-note {
  margin: 4px 0 0;
  font-size: 11px;
  color: #fbbf24;
  opacity: 0.85;
}

/* 最新运行 */
.run-strip {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
  padding: 8px 0 2px;
}
.run-chip {
  position: relative;
  padding: 10px 12px;
  border-radius: 10px;
  background: rgba(5, 10, 20, 0.55);
  border: 1px solid rgba(148, 163, 184, 0.14);
}
.run-chip-label {
  display: flex;
  justify-content: space-between;
  font-size: 11px;
  color: #8ea0bd;
  letter-spacing: 0.8px;
}
.run-chip-label a { font-size: 12px; text-decoration: none; }
.run-chip-label a::after { content: ''; position: absolute; inset: 0; border-radius: 10px; }
.run-chip-label a:is(:hover, :focus-visible)::after { outline: 1px solid var(--accent-cyan); }
.run-chip-id {
  margin-top: 4px;
  font-size: 14px;
  color: #e6edf7;
}
.run-chip-meta {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  margin-top: 4px;
  font-size: 11px;
  color: #a8b3c7;
}

@media (max-width: 1280px) {
  .span-3,
  .span-4,
  .span-5,
  .span-7 {
    grid-column: span 12;
  }
}
@media (max-width: 960px) {
  .ov-hero {
    flex-direction: column;
    align-items: flex-start;
  }
  .ov-title h2 {
    font-size: 22px;
    letter-spacing: 2px;
  }
}
</style>
