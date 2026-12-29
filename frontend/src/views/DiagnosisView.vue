<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import BaseChart from '../components/BaseChart.vue'
import { verticalGradient, type EChartsOption } from '../utils/chartTheme'
import { listRuns as listCorrelationRuns, type CorrelationRun } from '../api/correlation'
import type { TaskRun } from '../api/tasks'
import {
  createRun,
  exportRun,
  getRun,
  listRuns,
  type DiagnosisCandidate,
  type DiagnosisEvidence,
  type DiagnosisPhenomenon,
  type DiagnosisReport,
  type DiagnosisRun,
  type ToolCall,
} from '../api/diagnosis'
import { shortId, statusMeta } from '../utils/format'
import { taskRunId, useTaskPolling } from '../utils/taskPolling'
import { useRunLink } from '../utils/useRunLink'

const runs = ref<DiagnosisRun[]>([])
const correlationRuns = ref<CorrelationRun[]>([])
const selectedId = ref<string | null>(null)
const requestedRun = useRunLink(selectedId, selectRun)
const detailRun = ref<DiagnosisRun | null>(null)
const detailReport = ref<DiagnosisReport | null>(null)
const detailToolCalls = ref<ToolCall[]>([])

const loading = ref(false)
const error = ref('')
const detailLoading = ref(false)
const detailError = ref('')

const selectedCrun = ref('')
const { creating, createError, interrupted, submit } = useTaskPolling('诊断', loadAll)
const exporting = ref(false)
const exportError = ref('')
let listVersion = 0
let detailVersion = 0
onUnmounted(() => {
  listVersion++
  detailVersion++
})

async function loadAll(task?: TaskRun) {
  const version = ++listVersion
  const selection = detailVersion
  loading.value = true
  error.value = ''
  try {
    const [rs, crs] = await Promise.all([listRuns(), listCorrelationRuns()])
    if (version !== listVersion) return
    runs.value = rs.items
    correlationRuns.value = crs.items
    if (!selectedCrun.value && crs.items.length) selectedCrun.value = crs.items[0].correlation_run_id
    if (selection !== detailVersion) return
    if (task) {
      const id = taskRunId(task, rs.items, 'diagnosis_run_id')
      if (id) await selectRun(id)
      else createError.value = '诊断已完成，但未找到本次任务对应的诊断运行。'
    } else if (!selectedId.value) {
      const id = requestedRun() ?? runs.value[0]?.diagnosis_run_id
      if (id) await selectRun(id)
    }
  } catch (e) {
    if (version === listVersion) error.value = (e as Error).message
  } finally {
    if (version === listVersion) loading.value = false
  }
}

async function selectRun(runId: string) {
  const version = ++detailVersion
  selectedId.value = runId
  detailLoading.value = true
  detailError.value = ''
  try {
    const res = await getRun(runId)
    if (version !== detailVersion) return
    detailRun.value = res.run
    detailReport.value = res.report
    detailToolCalls.value = res.tool_calls || []
  } catch (e) {
    if (version !== detailVersion) return
    detailError.value = (e as Error).message
    detailRun.value = null
    detailReport.value = null
    detailToolCalls.value = []
  } finally {
    if (version === detailVersion) detailLoading.value = false
  }
}

function onCreate() {
  if (!selectedCrun.value) {
    createError.value = '请先选择一个关联运行（correlation_run_id）'
    return
  }
  return submit(() => createRun(selectedCrun.value))
}

async function onExport(format: 'md' | 'json') {
  if (!selectedId.value) return
  exporting.value = true
  exportError.value = ''
  try {
    await exportRun(selectedId.value, format)
  } catch (e) {
    exportError.value = (e as Error).message
  } finally {
    exporting.value = false
  }
}

function fmtTime(v: string | null): string {
  if (!v) return '—'
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString()
}

function severityTone(s: string | null): string {
  if (s === 'HIGH') return 'red'
  if (s === 'MEDIUM') return 'amber'
  if (s === 'LOW') return 'blue'
  return 'gray'
}

function refTypeBadge(t: string): string {
  if (t === 'knowledge') return 'badge-green'
  if (t === 'detection_result') return 'badge-blue'
  if (t === 'metric_record') return 'badge-amber'
  if (t === 'graph_edge') return 'badge-purple'
  return 'badge-gray'
}

function itemsCount(tc: ToolCall): number {
  const it = tc.items
  return Array.isArray(it) ? it.length : 0
}

const phenomena = computed<DiagnosisPhenomenon[]>(() => detailReport.value?.phenomena ?? [])
const candidates = computed<DiagnosisCandidate[]>(() => detailReport.value?.candidates ?? [])
const evidence = computed<DiagnosisEvidence[]>(() => detailReport.value?.evidence ?? [])
const topCandidate = computed(() => candidates.value.find((c) => c.rank === 1) ?? null)
const reasoning = computed(() => detailReport.value?.reasoning ?? '')
const uncertainty = computed(() => detailReport.value?.uncertainty ?? '')
const toConfirm = computed<string[]>(() => detailReport.value?.to_confirm ?? [])

// ---------- 量化视图：事实/推理计数 + 证据来源 + 工具调用条数 ----------
const factTiles = computed(() => [
  { label: '故障现象', value: phenomena.value.length, hint: '结构化现象条目' },
  { label: '事实证据', value: evidence.value.length, hint: '可追溯引用（facts）' },
  { label: '推理候选', value: candidates.value.length, hint: '根因排序候选（inference）' },
  { label: '待确认', value: toConfirm.value.length, hint: '需人工核实事项' },
])

const evidenceTypeCounts = computed(() => {
  const counts = new Map<string, number>()
  for (const e of evidence.value) {
    const key = e.ref_type || 'unknown'
    counts.set(key, (counts.get(key) ?? 0) + 1)
  }
  return [...counts.entries()]
    .map(([name, value]) => ({ name, value }))
    .sort((a, b) => b.value - a.value)
})

const evidenceOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
  legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
  series: [
    {
      type: 'pie',
      radius: ['50%', '72%'],
      center: ['50%', '44%'],
      label: { show: false },
      data: evidenceTypeCounts.value,
    },
  ],
}))

const toolCallRows = computed(() =>
  detailToolCalls.value.map((tc, i) => ({
    label: `#${i + 1} ${tc.tool}`,
    count: itemsCount(tc),
    available: tc.available,
  })),
)

const toolCallOption = computed<EChartsOption>(() => {
  const rows = [...toolCallRows.value].reverse()
  return {
    grid: { left: 8, right: 28, top: 10, bottom: 8, containLabel: true },
    tooltip: { trigger: 'axis', axisPointer: { type: 'shadow' } },
    xAxis: { type: 'value', minInterval: 1 },
    yAxis: { type: 'category', data: rows.map((r) => r.label), axisLabel: { fontSize: 11 } },
    series: [
      {
        type: 'bar',
        barMaxWidth: 20,
        data: rows.map((r) => ({
          value: r.count,
          itemStyle: {
            borderRadius: [0, 4, 4, 0],
            color: r.available
              ? verticalGradient('rgba(34,211,238,.9)', 'rgba(34,211,238,.15)')
              : 'rgba(148,163,184,.35)',
          },
        })),
        label: { show: true, position: 'right', color: '#a8b3c7', fontSize: 11 },
      },
    ],
  }
})

onMounted(loadAll)
</script>

<template>
  <section>
    <h2 class="page-title">智能诊断与根因报告</h2>
    <p class="page-sub">基于 M3 异常检测 + M4 关联结果，结合知识库 RAG 检索证据，生成结构化、可追溯的故障诊断报告。</p>

    <div class="panel trigger-panel">
      <div class="panel-head">
        <h3>触发诊断</h3>
        <span class="muted tip">选择一个已完成的关联运行，生成诊断报告</span>
      </div>
      <div class="row">
        <label>
          关联运行
          <select v-model="selectedCrun">
            <option v-for="c in correlationRuns" :key="c.correlation_run_id" :value="c.correlation_run_id">
              {{ shortId(c.correlation_run_id) }} · {{ fmtTime(c.created_at) }}
            </option>
          </select>
        </label>
        <button @click="onCreate" :disabled="creating || !selectedCrun">
          {{ creating ? '诊断中…' : interrupted ? '继续查询已受理任务' : '触发诊断' }}
        </button>
        <span v-if="createError" class="err">{{ createError }}</span>
      </div>
    </div>

    <div class="cols">
      <div class="col">
        <div class="panel">
          <div class="panel-head">
            <h3>诊断运行</h3>
            <button class="btn-link" @click="loadAll()" :disabled="loading">刷新</button>
          </div>
          <p v-if="loading" class="muted">加载中…</p>
          <p v-else-if="error" class="err">{{ error }}</p>
          <ul v-else class="run-list">
            <li
              v-for="r in runs"
              :key="r.diagnosis_run_id"
              :class="{ selected: r.diagnosis_run_id === selectedId }"
              @click="selectRun(r.diagnosis_run_id)"
            >
              <div class="run-row">
                <span class="run-id mono" :title="r.diagnosis_run_id">{{ shortId(r.diagnosis_run_id) }}</span>
                <span :class="['badge', 'badge-' + statusMeta(r.status).tone]">{{ statusMeta(r.status).label }}</span>
              </div>
              <div class="run-sub muted mono" :title="r.correlation_run_id">关联 {{ shortId(r.correlation_run_id) }}</div>
              <div class="run-sub muted">{{ fmtTime(r.created_at) }}</div>
            </li>
            <li v-if="!runs.length" class="run-empty muted">暂无诊断运行</li>
          </ul>
        </div>
      </div>

      <div class="col col-2">
        <div v-if="detailLoading" class="panel"><p class="muted">加载详情…</p></div>
        <div v-else-if="detailError" class="panel"><p class="err">{{ detailError }}</p></div>
        <template v-else-if="detailRun">
          <div class="panel">
            <div class="panel-head">
              <h3>诊断详情与报告</h3>
              <div class="row">
                <span class="muted">导出报告</span>
                <button class="btn-link" @click="onExport('md')" :disabled="!detailReport || exporting">
                  {{ exporting ? '导出中…' : 'Markdown' }}
                </button>
                <button class="btn-link" @click="onExport('json')" :disabled="!detailReport || exporting">JSON</button>
                <span v-if="exportError" class="err">{{ exportError }}</span>
              </div>
            </div>
            <div class="kv"><span class="k">诊断运行</span><span class="mono" :title="detailRun.diagnosis_run_id">{{ shortId(detailRun.diagnosis_run_id) }}</span></div>
            <div class="kv"><span class="k">关联运行</span><span class="mono" :title="detailRun.correlation_run_id">{{ shortId(detailRun.correlation_run_id) }}</span></div>
            <div class="kv"><span class="k">状态</span><span :class="['badge', 'badge-' + statusMeta(detailRun.status).tone]">{{ statusMeta(detailRun.status).label }}</span></div>
            <div class="kv"><span class="k">结果码</span><span>{{ detailRun.business_result_code || '—' }}</span></div>
            <div class="kv"><span class="k">时间</span><span>{{ fmtTime(detailRun.started_at) }} → {{ fmtTime(detailRun.finished_at) }}</span></div>
            <div v-if="topCandidate" class="kv-top">
              <div class="kv-top-label">诊断结论 · 首选根因</div>
              <div class="kv-top-body">
                <span class="badge badge-green">rank {{ topCandidate.rank }}</span>
                <strong class="kv-top-name">{{ topCandidate.entity_name || shortId(topCandidate.entity_id) }}</strong>
                <span class="muted mono">score {{ topCandidate.score }}</span>
              </div>
              <p v-if="topCandidate.uncertainty" class="muted kv-top-note">{{ topCandidate.uncertainty }}</p>
            </div>
          </div>

          <!-- 量化视图 -->
          <template v-if="detailReport">
            <div class="panel">
              <h3>量化视图</h3>
              <p class="chart-note">
                事实（可追溯证据）与推理（候选根因）分开计数，避免把模型推断当作已证事实。
              </p>
              <div class="stat-tiles">
                <div v-for="t in factTiles" :key="t.label" class="stat-tile">
                  <div class="stat-label">{{ t.label }}</div>
                  <div class="stat-value">{{ t.value }}</div>
                  <div class="stat-hint">{{ t.hint }}</div>
                </div>
              </div>
            </div>

            <div class="chart-grid chart-grid-2">
              <div class="panel chart-card">
                <h4>证据来源构成</h4>
                <BaseChart
                  v-if="evidenceTypeCounts.length"
                  :option="evidenceOption"
                  :height="250"
                />
                <div v-else class="chart-empty">暂无证据</div>
              </div>
              <div class="panel chart-card">
                <h4>工具调用条数（按调用顺序）</h4>
                <BaseChart
                  v-if="toolCallRows.length"
                  :option="toolCallOption"
                  :height="250"
                />
                <div v-else class="chart-empty">无工具调用记录</div>
              </div>
            </div>
          </template>

          <div v-if="detailReport" class="panel">
            <h3>故障现象</h3>
            <p v-if="!phenomena.length" class="muted">无现象记录。</p>
            <div v-for="p in phenomena" :key="p.event_id" class="task sub-task">
              <div class="kv"><span class="k">事件</span><span class="mono" :title="p.event_id">{{ shortId(p.event_id) }}</span></div>
              <div class="kv"><span class="k">时间窗</span><span>{{ p.window }}</span></div>
              <div class="kv"><span class="k">严重度</span><span :class="['badge', 'badge-' + severityTone(p.severity)]">{{ p.severity || '—' }}</span></div>
              <div class="kv">
                <span class="k">涉及实体</span>
                <span><span v-for="n in p.entities" :key="n" class="tag-anom">{{ n }}</span></span>
              </div>
            </div>
          </div>

          <div v-if="detailReport" class="panel">
            <h3>根因候选</h3>
            <p v-if="!candidates.length" class="muted">无候选。</p>
            <table v-else class="tbl">
              <colgroup><col style="width:10%" /><col style="width:30%" /><col style="width:14%" /><col style="width:46%" /></colgroup>
              <thead><tr><th>排名</th><th>实体</th><th>分数</th><th>证据摘要 / 不确定性</th></tr></thead>
              <tbody>
                <tr v-for="c in candidates" :key="c.entity_id + '-' + c.rank" :class="{ 'row-top': c.rank === 1 }">
                  <td><span :class="['badge', c.rank === 1 ? 'badge-green' : 'badge-gray']">{{ c.rank }}</span></td>
                  <td><strong>{{ c.entity_name || shortId(c.entity_id) }}</strong><div class="mono muted" :title="c.entity_id">{{ shortId(c.entity_id) }}</div></td>
                  <td class="mono">{{ c.score }}</td>
                  <td>{{ c.evidence_summary }}<div v-if="c.uncertainty" class="muted">{{ c.uncertainty }}</div></td>
                </tr>
              </tbody>
            </table>
          </div>

          <div v-if="detailReport" class="panel">
            <h3>证据（可追溯引用）</h3>
            <p v-if="!evidence.length" class="muted">无证据。</p>
            <table v-else class="tbl">
              <colgroup><col style="width:16%" /><col style="width:22%" /><col style="width:54%" /><col style="width:8%" /></colgroup>
              <thead><tr><th>类型</th><th>引用 ref_id</th><th>摘要</th><th>可用</th></tr></thead>
              <tbody>
                <tr v-for="(e, i) in evidence" :key="e.ref_id + '-' + i">
                  <td><span :class="['badge', refTypeBadge(e.ref_type)]">{{ e.ref_type }}</span></td>
                  <td class="mono" :title="e.ref_id">{{ shortId(e.ref_id) }}</td>
                  <td>{{ e.summary }}</td>
                  <td><span :class="['badge', e.available ? 'badge-green' : 'badge-gray']">{{ e.available ? '是' : '否' }}</span></td>
                </tr>
              </tbody>
            </table>
          </div>

          <div v-if="detailReport" class="panel">
            <h3>推理过程</h3>
            <p v-if="reasoning" class="reasoning">{{ reasoning }}</p>
            <p v-else class="muted">无推理文本（mock LLM 模式下由报告组装器填充）。</p>
          </div>

          <div v-if="detailReport" class="panel">
            <h3>不确定性与待确认</h3>
            <div class="kv"><span class="k">不确定性</span><span>{{ uncertainty || '—' }}</span></div>
            <h4>待确认事项</h4>
            <ul v-if="toConfirm.length" class="confirm-list">
              <li v-for="(t, i) in toConfirm" :key="i">{{ t }}</li>
            </ul>
            <p v-else class="muted">无待确认事项。</p>
          </div>

          <div class="panel">
            <h3>工具调用记录</h3>
            <p v-if="!detailToolCalls.length" class="muted">无工具调用记录。</p>
            <table v-else class="tbl">
              <colgroup><col style="width:26%" /><col style="width:10%" /><col style="width:10%" /><col style="width:54%" /></colgroup>
              <thead><tr><th>工具</th><th>可用</th><th>条数</th><th>说明</th></tr></thead>
              <tbody>
                <tr v-for="(tc, i) in detailToolCalls" :key="tc.tool + '-' + i">
                  <td class="mono">{{ tc.tool }}</td>
                  <td><span :class="['badge', tc.available ? 'badge-green' : 'badge-gray']">{{ tc.available ? '是' : '否' }}</span></td>
                  <td>{{ itemsCount(tc) }}</td>
                  <td class="muted">{{ tc.reason || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
        <div v-else class="panel"><p class="muted">选择左侧运行查看诊断报告。</p></div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.page-title { margin: 0 0 4px; font-size: 22px; font-weight: 700; color: #111827; }
.page-sub { margin: 0 0 18px; font-size: 13px; color: #6b7280; }
.cols { align-items: flex-start; }
.panel-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.panel-head h3 { margin: 0; }
.panel h3 { border-left: 3px solid #2563eb; padding-left: 10px; }
.tip { font-size: 12px; }
.trigger-panel { margin-top: 0; }
.btn-link { border: 1px solid #d1d5db; background: #fff; border-radius: 6px; padding: 3px 12px; font-size: 13px; cursor: pointer; color: #374151; transition: all 0.15s ease; }
.btn-link:hover:not(:disabled) { border-color: #2563eb; color: #2563eb; }
.btn-link:disabled { opacity: 0.5; cursor: default; }
.err { color: #b91c1c; }

.run-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.run-list li { padding: 10px 12px; border: 1px solid #e5e7eb; border-radius: 8px; cursor: pointer; background: #fff; transition: all 0.15s ease; }
.run-list li:hover { border-color: #93c5fd; background: #f8fbff; }
.run-list li.selected { border-color: #2563eb; background: #eff6ff; box-shadow: inset 0 0 0 1px #2563eb; }
.run-row { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
.run-id { font-weight: 600; color: #1f2937; font-size: 14px; }
.run-sub { font-size: 12px; margin-top: 2px; }
.run-empty { padding: 18px 8px; text-align: center; border: 1px dashed #e5e7eb; border-radius: 8px; font-size: 13px; }

.kv-top { margin-top: 10px; padding: 12px 14px; background: linear-gradient(135deg, #f0fdf4, #ecfdf5); border: 1px solid #bbf7d0; border-radius: 8px; }
.kv-top-label { font-size: 12px; font-weight: 600; color: #166534; letter-spacing: 0.5px; margin-bottom: 4px; }
.kv-top-body { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.kv-top-name { font-size: 16px; color: #14532d; }
.kv-top-note { margin: 6px 0 0; font-size: 12px; }

.sub-task { margin-top: 10px; padding: 12px 14px; }
.tbl { table-layout: fixed; }
.tbl th, .tbl td { word-break: break-word; overflow-wrap: anywhere; vertical-align: top; }
.row-top td { background: #f0fdf4; }
.row-top td:first-child { box-shadow: inset 3px 0 0 #16a34a; }
.reasoning { white-space: pre-wrap; line-height: 1.7; color: #1f2937; }
.confirm-list { margin: 6px 0 0; padding-left: 20px; }
.confirm-list li { line-height: 1.7; color: #374151; }
</style>
