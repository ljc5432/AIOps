<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import {
  createRun,
  getRun,
  listRuns,
  type AnomalyEvent,
  type CorrelationRun,
  type RootCauseCandidate,
} from '../api/correlation'
import { listRuns as listDetectionRuns, type DetectionRun } from '../api/detection'
import { getTask, type TaskRun } from '../api/tasks'
import { shortId } from '../utils/format'

const TERMINAL = new Set(['SUCCEEDED', 'PARTIAL_SUCCEEDED', 'FAILED', 'CANCELED', 'TIMED_OUT'])

const runs = ref<CorrelationRun[]>([])
const loading = ref(false)
const error = ref('')
const selectedId = ref<string | null>(null)
const detailLoading = ref(false)
const detailError = ref('')
const events = ref<AnomalyEvent[]>([])
const candidates = ref<RootCauseCandidate[]>([])
const detailRun = ref<CorrelationRun | null>(null)

// 触发关联：检测运行下拉（仅 SUCCEEDED）+ 触发按钮 + 轮询
const detectionRuns = ref<DetectionRun[]>([])
const detectionRunsLoading = ref(false)
const selectedDetectionRun = ref('')
const creating = ref(false)
const createError = ref('')
const createStatus = ref('')
let timer: number | null = null

function stopPolling() {
  if (timer !== null) {
    clearInterval(timer)
    timer = null
  }
}
onUnmounted(stopPolling)

async function loadRuns() {
  loading.value = true
  error.value = ''
  try {
    const res = await listRuns()
    runs.value = res.items
    if (!selectedId.value && runs.value.length) {
      await selectRun(runs.value[0].correlation_run_id)
    }
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    loading.value = false
  }
}

async function selectRun(runId: string) {
  selectedId.value = runId
  detailLoading.value = true
  detailError.value = ''
  try {
    const res = await getRun(runId)
    detailRun.value = res.run
    events.value = res.events
    candidates.value = res.candidates
  } catch (e) {
    detailError.value = (e as Error).message
    detailRun.value = null
    events.value = []
    candidates.value = []
  } finally {
    detailLoading.value = false
  }
}

async function loadDetectionRuns() {
  detectionRunsLoading.value = true
  try {
    const res = await listDetectionRuns()
    // 后端 DetectionRunOut 不带 status，需用 task_id 查任务状态，只保留 SUCCEEDED
    const okFlags = await Promise.all(
      res.items.map(async (r) => {
        if (!r.task_id) return false
        try {
          const t = await getTask(r.task_id)
          return t.status === 'SUCCEEDED'
        } catch {
          return false
        }
      }),
    )
    detectionRuns.value = res.items.filter((_, i) => okFlags[i])
    if (!selectedDetectionRun.value && detectionRuns.value.length) {
      selectedDetectionRun.value = detectionRuns.value[0].detection_run_id
    }
  } catch {
    // 检测运行加载失败不阻断关联列表展示
    detectionRuns.value = []
  } finally {
    detectionRunsLoading.value = false
  }
}

async function onCreate() {
  if (!selectedDetectionRun.value) {
    createError.value = '请先选择一个检测运行'
    return
  }
  creating.value = true
  createError.value = ''
  createStatus.value = '已提交，运行中…'
  stopPolling()
  try {
    const task: TaskRun = await createRun(selectedDetectionRun.value)
    timer = window.setInterval(async () => {
      const t = await getTask(task.task_id)
      if (TERMINAL.has(t.status)) {
        stopPolling()
        creating.value = false
        createStatus.value = ''
        if (t.status === 'SUCCEEDED') {
          await loadRuns()
          const refId = t.output_refs?.correlation_run_id
          const newId =
            (typeof refId === 'string' ? refId : undefined) || runs.value[0]?.correlation_run_id
          if (newId) await selectRun(newId)
        } else {
          createError.value = t.error_summary || '关联任务失败'
        }
      }
    }, 1000)
  } catch (e) {
    creating.value = false
    createStatus.value = ''
    createError.value = (e as Error).message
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

function compactNumbers(text: string): string {
  return text.replace(/\d+(?:\.\d+)?/g, (m) => {
    const n = Number(m)
    if (!Number.isFinite(n) || Math.abs(n) < 1000) return m
    if (Math.abs(n) >= 1e9) return (n / 1e9).toFixed(2) + 'B'
    if (Math.abs(n) >= 1e6) return (n / 1e6).toFixed(2) + 'M'
    return (n / 1e3).toFixed(2) + 'K'
  })
}

function evidenceBadge(type: string): string {
  if (type === 'metric') return 'badge-blue'
  if (type === 'topology') return 'badge-purple'
  if (type === 'event') return 'badge-amber'
  return 'badge-gray'
}

const topCandidate = computed(() => candidates.value.find((c) => c.rank === 1) ?? null)

const maxScore = computed(() => {
  const vals = candidates.value.map((c) => c.score)
  return vals.length ? Math.max(...vals) : 1
})

function scorePct(c: RootCauseCandidate): number {
  const max = maxScore.value || 1
  return Math.min(100, Math.round((c.score / max) * 100))
}

onMounted(() => {
  void loadRuns()
  void loadDetectionRuns()
})
</script>

<template>
  <section>
    <h2 class="page-title">异常关联与根因候选分析</h2>
    <p class="page-sub">聚合异常事件、拓扑依赖与时间窗口，对根因实体进行打分排序，辅助快速定位故障源头。</p>

    <div class="panel trigger-panel">
      <div class="panel-head">
        <h3>触发关联</h3>
        <span class="muted tip">选择一个已完成（SUCCEEDED）的检测运行，生成关联事件与根因候选</span>
      </div>
      <div class="row">
        <label>
          检测运行
          <select v-model="selectedDetectionRun" :disabled="creating || detectionRunsLoading">
            <option v-for="r in detectionRuns" :key="r.detection_run_id" :value="r.detection_run_id">
              {{ shortId(r.detection_run_id) }} · {{ fmtTime(r.started_at) }}
            </option>
          </select>
        </label>
        <button @click="onCreate" :disabled="creating || !selectedDetectionRun || !detectionRuns.length">
          {{ creating ? '运行中…' : '触发关联' }}
        </button>
        <span v-if="createError" class="err">{{ createError }}</span>
        <span v-else-if="creating" class="muted tip">{{ createStatus }}</span>
        <span v-else-if="detectionRunsLoading" class="muted tip">加载检测运行…</span>
        <span v-else-if="!detectionRuns.length" class="muted tip">暂无可触发的检测运行（需先在「检测」页完成一次成功检测）</span>
      </div>
    </div>

    <div class="cols">
      <div class="col">
        <div class="panel">
          <div class="panel-head">
            <h3>关联运行</h3>
            <button class="btn-link" @click="loadRuns" :disabled="loading">刷新</button>
          </div>
          <p v-if="loading" class="muted">加载中…</p>
          <p v-else-if="error" class="err">{{ error }}</p>
          <ul v-else class="run-list">
            <li
              v-for="r in runs"
              :key="r.correlation_run_id"
              :class="{ selected: r.correlation_run_id === selectedId }"
              @click="selectRun(r.correlation_run_id)"
            >
              <div class="run-row">
                <span class="run-id mono" :title="r.correlation_run_id">{{ shortId(r.correlation_run_id) }}</span>
                <span class="muted run-time">{{ fmtTime(r.created_at) }}</span>
              </div>
              <div class="run-sub muted mono" :title="r.detection_run_id">来源检测 {{ shortId(r.detection_run_id) }}</div>
              <div class="run-badges">
                <span class="badge badge-blue">事件 {{ r.result_summary?.events ?? 0 }}</span>
                <span class="badge badge-green">候选 {{ r.result_summary?.candidates ?? 0 }}</span>
              </div>
            </li>
            <li v-if="!runs.length" class="run-empty muted">暂无关联运行（可通过 API 触发：POST /api/correlation/runs）</li>
          </ul>
        </div>
      </div>

      <div class="col col-2">
        <div v-if="detailLoading" class="panel"><p class="muted">加载详情…</p></div>
        <div v-else-if="detailError" class="panel"><p class="err">{{ detailError }}</p></div>
        <template v-else-if="detailRun">
          <div class="panel">
            <div class="kv">
              <span class="k">运行</span>
              <span class="mono" :title="detailRun.correlation_run_id">{{ shortId(detailRun.correlation_run_id) }}</span>
            </div>
            <div class="kv">
              <span class="k">时间窗</span>
              <span>{{ fmtTime(detailRun.started_at) }} → {{ fmtTime(detailRun.finished_at) }}</span>
            </div>
            <div class="kv">
              <span class="k">统计</span>
              <span>事件 {{ events.length }} · 候选 {{ candidates.length }}</span>
            </div>
            <div v-if="topCandidate" class="kv-top">
              <div class="kv-top-label">首选根因候选</div>
              <div class="kv-top-body">
                <span class="badge badge-green">rank 1</span>
                <strong class="kv-top-name">{{ topCandidate.entity_name || shortId(topCandidate.entity_id) }}</strong>
                <span class="muted mono">score {{ topCandidate.score }}</span>
              </div>
              <p v-if="topCandidate.uncertainty" class="muted kv-top-note">{{ topCandidate.uncertainty }}</p>
            </div>
          </div>

          <div class="panel">
            <h3>异常事件</h3>
            <p v-if="!events.length" class="muted">无异常事件。</p>
            <div v-for="ev in events" :key="ev.anomaly_event_id" class="task">
              <div class="kv">
                <span class="k">时间窗</span>
                <span>{{ fmtTime(ev.event_start) }} → {{ fmtTime(ev.event_end) }}</span>
              </div>
              <div class="kv">
                <span class="k">严重度</span>
                <span :class="['badge', 'badge-' + severityTone(ev.severity)]">{{ ev.severity || '—' }}</span>
              </div>
              <div class="kv">
                <span class="k">参与实体</span>
                <span>
                  <span v-for="n in ev.participant_names" :key="n" class="tag-anom">{{ n }}</span>
                </span>
              </div>
            </div>
          </div>

          <div class="panel">
            <h3>根因候选排序</h3>
            <p v-if="!candidates.length" class="muted">无候选（该检测运行未检出异常）。</p>
            <table v-else class="tbl">
              <colgroup>
                <col style="width: 9%" />
                <col style="width: 25%" />
                <col style="width: 14%" />
                <col style="width: 52%" />
              </colgroup>
              <thead>
                <tr>
                  <th>排名</th>
                  <th>实体</th>
                  <th>分数</th>
                  <th>证据</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="c in candidates" :key="c.root_cause_candidate_id" :class="{ 'row-top': c.rank === 1 }">
                  <td>
                    <span :class="['badge', c.rank === 1 ? 'badge-green' : 'badge-gray']">{{ c.rank }}</span>
                  </td>
                  <td>
                    <strong>{{ c.entity_name || shortId(c.entity_id) }}</strong>
                    <div class="mono muted" :title="c.entity_id">{{ shortId(c.entity_id) }}</div>
                  </td>
                  <td>
                    <div class="score-cell">
                      <div class="score-bar">
                        <div class="score-bar-fill" :style="{ width: scorePct(c) + '%' }"></div>
                      </div>
                      <span class="score-num">{{ c.score }}</span>
                    </div>
                  </td>
                  <td>
                    <ul class="evidence-list">
                      <li v-for="(e, i) in c.evidence" :key="i">
                        <span :class="['badge', evidenceBadge(e.type)]">{{ e.type }}</span>
                        <span class="evidence-text">{{ compactNumbers(e.summary) }}</span>
                      </li>
                    </ul>
                    <div v-if="c.uncertainty" class="muted">{{ c.uncertainty }}</div>
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
        <div v-else class="panel"><p class="muted">选择左侧运行查看详情。</p></div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.page-title {
  margin: 0 0 4px;
  font-size: 22px;
  font-weight: 700;
  color: #111827;
}
.page-sub {
  margin: 0 0 18px;
  font-size: 13px;
  color: #6b7280;
}
.cols {
  align-items: flex-start;
}
.panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.panel-head h3 {
  margin: 0;
}
.panel h3 {
  border-left: 3px solid #2563eb;
  padding-left: 10px;
}
.btn-link {
  border: 1px solid #d1d5db;
  background: #fff;
  border-radius: 6px;
  padding: 3px 12px;
  font-size: 13px;
  cursor: pointer;
  color: #374151;
  transition: all 0.15s ease;
}
.btn-link:hover:not(:disabled) {
  border-color: #2563eb;
  color: #2563eb;
}
.btn-link:disabled {
  opacity: 0.5;
  cursor: default;
}
.err {
  color: #b91c1c;
}
.trigger-panel {
  margin-top: 0;
}
.tip {
  font-size: 12px;
}

/* 运行列表卡片 */
.run-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.run-list li {
  padding: 10px 12px;
  border: 1px solid #e5e7eb;
  border-radius: 8px;
  cursor: pointer;
  background: #fff;
  transition: all 0.15s ease;
}
.run-list li:hover {
  border-color: #93c5fd;
  background: #f8fbff;
}
.run-list li.selected {
  border-color: #2563eb;
  background: #eff6ff;
  box-shadow: inset 0 0 0 1px #2563eb;
}
.run-row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8px;
}
.run-id {
  font-weight: 600;
  color: #1f2937;
  font-size: 14px;
}
.run-time {
  font-size: 12px;
  white-space: nowrap;
}
.run-sub {
  font-size: 12px;
  margin-top: 2px;
}
.run-badges {
  margin-top: 6px;
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.run-empty {
  padding: 18px 8px;
  text-align: center;
  border: 1px dashed #e5e7eb;
  border-radius: 8px;
  font-size: 13px;
}

/* 首选根因横幅 */
.kv-top {
  margin-top: 10px;
  padding: 12px 14px;
  background: linear-gradient(135deg, #f0fdf4, #ecfdf5);
  border: 1px solid #bbf7d0;
  border-radius: 8px;
}
.kv-top-label {
  font-size: 12px;
  font-weight: 600;
  color: #166534;
  letter-spacing: 0.5px;
  margin-bottom: 4px;
}
.kv-top-body {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.kv-top-name {
  font-size: 16px;
  color: #14532d;
}
.kv-top-note {
  margin: 6px 0 0;
  font-size: 12px;
}

/* 候选表 */
.tbl {
  table-layout: fixed;
}
.tbl th,
.tbl td {
  word-break: break-word;
  overflow-wrap: anywhere;
  vertical-align: top;
}
.row-top td {
  background: #f0fdf4;
}
.row-top td:first-child {
  box-shadow: inset 3px 0 0 #16a34a;
}
.score-cell {
  min-width: 0;
}
.score-bar {
  height: 6px;
  background: #f3f4f6;
  border-radius: 3px;
  overflow: hidden;
  margin-bottom: 5px;
}
.score-bar-fill {
  height: 100%;
  border-radius: 3px;
  background: linear-gradient(90deg, #93c5fd, #2563eb);
  transition: width 0.3s ease;
}
.row-top .score-bar-fill {
  background: linear-gradient(90deg, #86efac, #16a34a);
}
.score-num {
  font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
  font-size: 13px;
  font-weight: 600;
  color: #1f2937;
}

/* 证据列表 */
.evidence-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.evidence-list li {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  line-height: 1.55;
}
.evidence-list .badge {
  flex-shrink: 0;
  margin-top: 1px;
}
.evidence-text {
  color: #374151;
  font-size: 13px;
}
</style>
