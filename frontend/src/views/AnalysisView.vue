<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import {
  getRun,
  getRunResults,
  listRuns,
  type DetectionResult,
  type DetectionRun,
} from '../api/detection'
import { shortId } from '../utils/format'

/** 无标签列时的评价边界固定说明文案（不得展示伪造指标数值）。 */
const BOUNDARY_TEXT = '当前数据集无标签列，Precision/Recall/F1/AUC 对照与评价在离线测试侧完成'

/** result_summary 中可能存在的在线评价指标字段（未来兼容）。 */
const METRIC_FIELDS: { key: string; label: string }[] = [
  { key: 'precision', label: 'Precision' },
  { key: 'recall', label: 'Recall' },
  { key: 'f1', label: 'F1' },
  { key: 'auc_roc', label: 'AUC-ROC' },
  { key: 'auc_pr', label: 'AUC-PR' },
]

const runs = ref<DetectionRun[]>([])
const selectedId = ref('')
const runDetail = ref<DetectionRun | null>(null)
const results = ref<DetectionResult[]>([])
const resultsTotal = ref(0)

const listLoading = ref(false)
const listError = ref('')
const detailLoading = ref(false)
const detailError = ref('')

const summary = computed<Record<string, unknown> | null>(() => runDetail.value?.result_summary ?? null)

function asNumber(v: unknown): number | null {
  return typeof v === 'number' && Number.isFinite(v) ? v : null
}

function fmtNum(v: number | null | undefined, digits = 4): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return '—'
  return v.toFixed(digits)
}

function fmtTime(v: string | null): string {
  if (!v) return '—'
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString()
}

/** 汇总 total：优先取 result_summary.total，否则回退到结果条数。 */
const totalCount = computed<number>(() => {
  const fromSummary = asNumber(summary.value?.total)
  if (fromSummary !== null) return fromSummary
  return results.value.length
})

/** 汇总 anomalous：优先取 result_summary.anomalous，否则回退到结果聚合。 */
const anomalousCount = computed<number>(() => {
  const fromSummary = asNumber(summary.value?.anomalous)
  if (fromSummary !== null) return fromSummary
  return results.value.filter((r) => r.predicted_label === 'ANOMALOUS').length
})

/** result_summary 中真实存在的数值型评价指标（无则为空，绝不伪造）。 */
const availableMetrics = computed(() =>
  METRIC_FIELDS.map((f) => ({ ...f, value: asNumber(summary.value?.[f.key]) })).filter(
    (m) => m.value !== null,
  ),
)
const hasMetrics = computed(() => availableMetrics.value.length > 0)

/** 预测标签计数（ANOMALOUS / NORMAL / 其它）。 */
const labelEntries = computed<{ label: string; count: number; pct: number }[]>(() => {
  const counts: Record<string, number> = {}
  for (const r of results.value) {
    const k = r.predicted_label || 'UNKNOWN'
    counts[k] = (counts[k] || 0) + 1
  }
  const total = results.value.length
  const order = ['ANOMALOUS', 'NORMAL']
  const keys = Object.keys(counts).sort((a, b) => {
    const ia = order.indexOf(a)
    const ib = order.indexOf(b)
    if (ia !== -1 || ib !== -1) return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib)
    return a.localeCompare(b)
  })
  return keys.map((k) => ({
    label: k,
    count: counts[k],
    pct: total > 0 ? (counts[k] / total) * 100 : 0,
  }))
})

/** anomaly_score 的 min / max / avg（仅基于结果中的数值）。 */
const scoreStats = computed<{ min: number | null; max: number | null; avg: number | null }>(() => {
  const scores = results.value
    .map((r) => asNumber(r.anomaly_score))
    .filter((v): v is number => v !== null)
  if (!scores.length) return { min: null, max: null, avg: null }
  const min = Math.min(...scores)
  const max = Math.max(...scores)
  const avg = scores.reduce((a, b) => a + b, 0) / scores.length
  return { min, max, avg }
})

function entityLabel(it: DetectionResult): string {
  return it.subject_name || shortId(it.subject_id)
}

function isAnomalous(label: string | null): boolean {
  return label === 'ANOMALOUS'
}

async function loadRuns() {
  listLoading.value = true
  listError.value = ''
  try {
    const resp = await listRuns()
    runs.value = resp.items
    if (!selectedId.value && runs.value.length) {
      await selectRun(runs.value[0].detection_run_id)
    }
  } catch (e: unknown) {
    listError.value = (e as Error).message
    runs.value = []
  } finally {
    listLoading.value = false
  }
}

async function selectRun(runId: string) {
  if (!runId) {
    selectedId.value = ''
    runDetail.value = null
    results.value = []
    resultsTotal.value = 0
    return
  }
  selectedId.value = runId
  detailLoading.value = true
  detailError.value = ''
  runDetail.value = null
  results.value = []
  resultsTotal.value = 0
  try {
    const [detail, res] = await Promise.all([getRun(runId), getRunResults(runId)])
    runDetail.value = detail
    results.value = res.items
    resultsTotal.value = res.total
  } catch (e: unknown) {
    detailError.value = (e as Error).message
  } finally {
    detailLoading.value = false
  }
}

function onSelectChange() {
  void selectRun(selectedId.value)
}

onMounted(loadRuns)
</script>

<template>
  <section>
    <h2 class="page-title">结果分析</h2>
    <p class="page-sub">选择一个检测运行，查看结果汇总、分数/标签分布与明细；评价指标如实展示可得内容并标注评价边界。</p>

    <div class="panel">
      <div class="panel-head">
        <h3>选择检测运行</h3>
        <button class="btn-link" @click="loadRuns" :disabled="listLoading">刷新</button>
      </div>
      <div class="row">
        <label>
          检测运行
          <select v-model="selectedId" @change="onSelectChange" :disabled="listLoading">
            <option value="" disabled>请选择检测运行</option>
            <option v-for="r in runs" :key="r.detection_run_id" :value="r.detection_run_id">
              {{ shortId(r.detection_run_id) }} · {{ r.detector_key || '—' }}
            </option>
          </select>
        </label>
        <span v-if="listLoading" class="muted">加载中…</span>
        <span v-else-if="listError" class="err">{{ listError }}</span>
        <span v-else-if="!runs.length" class="muted">暂无检测运行</span>
      </div>
    </div>

    <template v-if="selectedId">
      <div v-if="detailLoading" class="panel"><p class="muted">加载运行详情…</p></div>
      <div v-else-if="detailError" class="panel"><p class="err">{{ detailError }}</p></div>

      <template v-else>
        <!-- Panel 1：汇总 -->
        <div class="panel">
          <h3>结果汇总</h3>
          <div v-if="runDetail" class="kv"><span class="k">运行 ID</span><span class="mono" :title="runDetail.detection_run_id">{{ shortId(runDetail.detection_run_id) }}</span></div>
          <div v-if="runDetail" class="kv"><span class="k">检测器</span><span>{{ runDetail.detector_key || '—' }}</span></div>
          <div v-if="runDetail" class="kv"><span class="k">数据集</span><span class="mono" :title="runDetail.dataset_version_id ?? undefined">{{ shortId(runDetail.dataset_version_id) }}</span></div>
          <div v-if="runDetail" class="kv"><span class="k">时间窗</span><span>{{ fmtTime(runDetail.window_start) }} → {{ fmtTime(runDetail.window_end) }}</span></div>

          <h4>计数</h4>
          <div class="kv"><span class="k">总记录数</span><span><b>{{ totalCount }}</b></span></div>
          <div class="kv"><span class="k">异常数</span><span><b :class="anomalousCount > 0 ? 'anom-count' : ''">{{ anomalousCount }}</b></span></div>

          <h4>评价指标</h4>
          <table v-if="hasMetrics" class="tbl metrics-tbl">
            <thead>
              <tr><th>指标</th><th>数值</th></tr>
            </thead>
            <tbody>
              <tr v-for="m in availableMetrics" :key="m.key">
                <td>{{ m.label }}</td>
                <td class="mono">{{ fmtNum(m.value) }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="muted boundary">{{ BOUNDARY_TEXT }}</p>
        </div>

        <!-- Panel 2：分布 -->
        <div class="panel">
          <h3>分布</h3>
          <h4>预测标签（predicted_label）</h4>
          <div v-if="labelEntries.length" class="dist">
            <div v-for="e in labelEntries" :key="e.label" class="dist-row">
              <span class="dist-label" :class="{ 'dist-label-anom': e.label === 'ANOMALOUS' }">
                {{ e.label === 'ANOMALOUS' ? '异常 (ANOMALOUS)' : e.label === 'NORMAL' ? '正常 (NORMAL)' : e.label }}
              </span>
              <span class="dist-bar-track">
                <span
                  class="dist-bar-fill"
                  :class="e.label === 'ANOMALOUS' ? 'fill-anom' : e.label === 'NORMAL' ? 'fill-norm' : 'fill-other'"
                  :style="{ width: e.pct + '%' }"
                />
              </span>
              <span class="dist-count mono">{{ e.count }}（{{ e.pct.toFixed(1) }}%）</span>
            </div>
          </div>
          <p v-else class="muted">暂无结果，无法统计标签分布。</p>

          <h4>异常分数（anomaly_score）</h4>
          <div v-if="scoreStats.min !== null" class="kv"><span class="k">最小值</span><span class="mono">{{ fmtNum(scoreStats.min) }}</span></div>
          <div v-if="scoreStats.max !== null" class="kv"><span class="k">最大值</span><span class="mono">{{ fmtNum(scoreStats.max) }}</span></div>
          <div v-if="scoreStats.avg !== null" class="kv"><span class="k">平均值</span><span class="mono">{{ fmtNum(scoreStats.avg) }}</span></div>
          <p v-if="scoreStats.min === null" class="muted">结果中无可用的 anomaly_score 数值。</p>
        </div>

        <!-- Panel 3：结果明细 -->
        <div class="panel">
          <h3>检测结果明细（共 {{ resultsTotal }} 条）</h3>
          <table v-if="results.length" class="tbl">
            <thead>
              <tr>
                <th>检测对象</th>
                <th>时间窗</th>
                <th>raw_score</th>
                <th>anomaly_score</th>
                <th>预测标签</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="it in results" :key="it.detection_result_id">
                <td :title="it.subject_id">{{ entityLabel(it) }}</td>
                <td class="mono">{{ it.start_time }} ~ {{ it.end_time }}</td>
                <td class="mono">{{ fmtNum(asNumber(it.raw_score)) }}</td>
                <td class="mono">{{ fmtNum(asNumber(it.anomaly_score)) }}</td>
                <td>
                  <span v-if="isAnomalous(it.predicted_label)" class="tag-anom">异常</span>
                  <span v-else-if="it.predicted_label === 'NORMAL'" class="tag-norm">正常</span>
                  <span v-else class="badge badge-gray">{{ it.predicted_label || '—' }}</span>
                </td>
              </tr>
            </tbody>
          </table>
          <p v-else class="muted">该运行暂无检测结果。</p>
        </div>
      </template>
    </template>

    <div v-else class="panel"><p class="muted">请先选择一个检测运行以查看分析结果。</p></div>
  </section>
</template>

<style scoped>
.page-title { margin: 0 0 4px; font-size: 22px; font-weight: 700; color: #111827; }
.page-sub { margin: 0 0 18px; font-size: 13px; color: #6b7280; }
.panel-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.panel-head h3 { margin: 0; }
.panel h3 { border-left: 3px solid #2563eb; padding-left: 10px; }
.btn-link { border: 1px solid #d1d5db; background: #fff; border-radius: 6px; padding: 3px 12px; font-size: 13px; cursor: pointer; color: #374151; transition: all 0.15s ease; }
.btn-link:hover:not(:disabled) { border-color: #2563eb; color: #2563eb; }
.btn-link:disabled { opacity: 0.5; cursor: default; }
.err { color: #b91c1c; }
.anom-count { color: #b91c1c; }
.boundary { font-size: 13px; line-height: 1.7; }
.metrics-tbl { max-width: 360px; }
.dist { display: flex; flex-direction: column; gap: 8px; margin-top: 4px; }
.dist-row { display: flex; align-items: center; gap: 10px; }
.dist-label { min-width: 160px; font-size: 13px; color: #374151; }
.dist-label-anom { color: #b91c1c; font-weight: 600; }
.dist-bar-track { flex: 1; height: 14px; background: #f3f4f6; border-radius: 7px; overflow: hidden; }
.dist-bar-fill { display: block; height: 100%; border-radius: 7px; min-width: 2px; }
.fill-anom { background: #ef4444; }
.fill-norm { background: #22c55e; }
.fill-other { background: #9ca3af; }
.dist-count { min-width: 110px; text-align: right; font-size: 12px; color: #4b5563; }
</style>
