<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref } from 'vue'
import cytoscape from 'cytoscape'
import BaseChart from '../components/BaseChart.vue'
import type { EChartsOption } from '../utils/chartTheme'
import { authHeaders, http } from '../api/client'
import {
  buildGraph,
  listDatasets,
  type DatasetVersion,
  type GraphSnapshot,
} from '../api/datasets'
import { getRunResults, listRuns, type DetectionResult, type DetectionRun } from '../api/detection'
import { getTask, type TaskRun } from '../api/tasks'
import { shortId, statusMeta } from '../utils/format'

const BASE = import.meta.env.VITE_API_BASE || ''
const TERMINAL = new Set(['SUCCEEDED', 'PARTIAL_SUCCEEDED', 'FAILED', 'CANCELED', 'TIMED_OUT'])

interface EntityMappingItem {
  entity_id: string
  external_entity_id: string
  entity_type: string | null
  source_id: string
}

interface GraphErrorBody {
  error?: { error_code?: string; message?: string }
}

const datasets = ref<DatasetVersion[]>([])
const selectedDatasetId = ref('')

const detectionRuns = ref<DetectionRun[]>([])
const selectedRunId = ref('')

const graph = ref<GraphSnapshot | null>(null)
const graphNotFound = ref(false)
const graphLoading = ref(false)
const graphError = ref('')
const cyError = ref('')

const building = ref(false)
const buildStatus = ref('')

const entityLabels = ref<Map<string, string>>(new Map())
const detectionResults = ref<Map<string, DetectionResult>>(new Map())
const anomalousIds = computed(() => {
  const ids = new Set<string>()
  for (const [id, result] of detectionResults.value) {
    if (result.predicted_label === 'ANOMALOUS') ids.add(id)
  }
  return ids
})

interface SelectedNode {
  entity_id: string | null
  node_type: string | null
}
interface SelectedEdge {
  cyId: string
  source: string | null
  target: string | null
  edge_type: string | null
  relation_id: string | null
}
const selectedNode = ref<SelectedNode | null>(null)
const selectedEdge = ref<SelectedEdge | null>(null)

const cyContainer = ref<HTMLDivElement | null>(null)
let cy: cytoscape.Core | null = null
let pollTimer: number | null = null
let pulseTimer: number | null = null
let pulseReset: number | null = null
let graphToken = 0
let runToken = 0

function stopPolling() {
  if (pollTimer !== null) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

/** 异常节点红移脉冲：周期放大/回缩外发光边框。 */
function stopPulse() {
  if (pulseReset !== null) {
    clearTimeout(pulseReset)
    pulseReset = null
  }
  if (pulseTimer !== null) {
    clearInterval(pulseTimer)
    pulseTimer = null
  }
}

function startPulse() {
  pulseTimer = window.setInterval(() => {
    if (!cy) return
    const nodes = cy.nodes('.anomaly')
    if (!nodes.length) return
    nodes.animate(
      { style: { 'border-width': 13, 'border-opacity': 0.45 } },
      { duration: 850 },
    )
    pulseReset = window.setTimeout(() => {
      pulseReset = null
      if (!cy) return
      nodes.animate({ style: { 'border-width': 5, 'border-opacity': 1 } }, { duration: 850 })
    }, 850)
  }, 1900)
}

function destroyCy() {
  stopPulse()
  if (cy) {
    try {
      cy.destroy()
    } catch {
      /* 销毁失败不影响页面 */
    }
    cy = null
  }
}

onUnmounted(() => {
  ++graphToken
  ++runToken
  stopPolling()
  destroyCy()
})

const filteredRuns = computed(() =>
  detectionRuns.value.filter((r) => r.dataset_version_id === selectedDatasetId.value),
)

async function loadDatasets() {
  try {
    const res = await listDatasets()
    datasets.value = res.items
    if (!selectedDatasetId.value && res.items.length) {
      selectedDatasetId.value = res.items[0].dataset_version_id
    }
  } catch (e) {
    graphError.value = (e as Error).message
  }
}

async function loadDetectionRuns() {
  try {
    const res = await listRuns()
    detectionRuns.value = res.items
  } catch {
    detectionRuns.value = []
  }
}

/**
 * 直接用 fetch 调用 /graph，以便读取后端 error_code 精确区分 GRAPH_NOT_FOUND。
 * 复用 api/client 的 http 无法拿到 error_code（只暴露 message），故在此内联。
 */
async function fetchGraph(
  id: string,
): Promise<{ found: false } | { found: true; data: GraphSnapshot }> {
  const res = await fetch(`${BASE}/api/datasets/${id}/graph`, { headers: authHeaders() })
  if (res.status === 404) {
    const body = (await res.json().catch(() => ({}))) as GraphErrorBody
    if (body.error?.error_code === 'GRAPH_NOT_FOUND') return { found: false }
    throw new Error(body.error?.message || `请求失败: ${res.status}`)
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => ({}))) as GraphErrorBody
    throw new Error(body.error?.message || `请求失败: ${res.status}`)
  }
  const data = (await res.json()) as GraphSnapshot
  return { found: true, data }
}

/**
 * 拉取实体映射，把内部 entity_id 映射为可读的 external_entity_id。
 * 不依赖尚未合入的 api/datasets.getEntities，避免与并行任务冲突；失败时回退为 entity_id。
 */
async function loadEntityLabels(id: string): Promise<Map<string, string>> {
  const map = new Map<string, string>()
  try {
    const res = await http<{ total: number; items: EntityMappingItem[] }>(
      `/api/datasets/${id}/entities`,
    )
    for (const it of res.items || []) {
      if (it.entity_id && it.external_entity_id) {
        map.set(it.entity_id, it.external_entity_id)
      }
    }
  } catch {
    /* 实体映射不可用时回退为 entity_id */
  }
  return map
}

function nodeLabel(eid: string | null): string {
  if (!eid) return '—'
  return entityLabels.value.get(eid) ?? eid
}

function buildElements(): cytoscape.ElementDefinition[] {
  const g = graph.value
  const elements: cytoscape.ElementDefinition[] = []
  if (!g) return elements
  const idSet = new Set<string>()
  g.nodes.forEach((n, i) => {
    const id = n.entity_id || `node_${i}`
    idSet.add(id)
    elements.push({
      data: { id, label: nodeLabel(n.entity_id), node_type: n.node_type || '' },
    })
  })
  g.edges.forEach((e, i) => {
    const src = e.source_node_id
    const tgt = e.target_node_id
    if (!src || !tgt || !idSet.has(src) || !idSet.has(tgt)) return
    elements.push({
      data: { id: `edge_${i}`, source: src, target: tgt, label: e.edge_type || '', relation_id: e.relation_id || '' },
    })
  })
  return elements
}

function applyHighlight() {
  if (!cy) return
  stopPulse()
  cy.nodes('.anomaly').stop(true, false).removeStyle('border-width border-opacity')
  cy.nodes().forEach((node) => {
    const id = node.id()
    node.toggleClass('anomaly', anomalousIds.value.has(id))
    node.toggleClass('unassessed', !detectionResults.value.has(id))
  })
  if (anomalousIds.value.size) startPulse()
}

function bindCyEvents() {
  if (!cy) return
  cy.on('tap', 'node', (evt) => {
    const id = evt.target.id()
    selectedEdge.value = null
    selectedNode.value =
      graph.value?.nodes.find((n) => n.entity_id === id) ?? {
        entity_id: id,
        node_type: (evt.target.data('node_type') as string | null) ?? null,
      }
    applySelection()
  })
  cy.on('tap', 'edge', (evt) => {
    const d = evt.target.data() as {
      source?: string
      target?: string
      label?: string
      relation_id?: string
    }
    selectedNode.value = null
    selectedEdge.value = {
      cyId: evt.target.id(),
      source: d.source ?? null,
      target: d.target ?? null,
      edge_type: d.label ?? null,
      relation_id: d.relation_id ?? null,
    }
    applySelection()
  })
  cy.on('tap', (evt) => {
    if (evt.target === cy) clearSelection()
  })
}

function applySelection() {
  if (!cy) return
  cy.elements().removeClass('selected')
  if (selectedNode.value?.entity_id) {
    const n = cy.getElementById(selectedNode.value.entity_id)
    if (n.length) n.addClass('selected')
  } else if (selectedEdge.value?.cyId) {
    const e = cy.getElementById(selectedEdge.value.cyId)
    if (e.length) e.addClass('selected')
  }
}

function clearSelection() {
  selectedNode.value = null
  selectedEdge.value = null
  applySelection()
}

const nodeDetail = computed(() => {
  const n = selectedNode.value
  if (!n) return null
  const eid = n.entity_id
  const det = eid ? detectionResults.value.get(eid) : undefined
  const edges = graph.value?.edges ?? []
  return {
    label: nodeLabel(eid),
    entity_id: eid,
    node_type: n.node_type,
    isAnomaly: !!eid && anomalousIds.value.has(eid),
    detection: det
      ? {
          raw_score: det.raw_score,
          anomaly_score: det.anomaly_score,
          predicted_label: det.predicted_label,
          start_time: det.start_time,
          end_time: det.end_time,
        }
      : null,
    outEdges: edges
      .filter((e) => e.source_node_id === eid)
      .map((e) => ({ target: nodeLabel(e.target_node_id), edge_type: e.edge_type })),
    inEdges: edges
      .filter((e) => e.target_node_id === eid)
      .map((e) => ({ source: nodeLabel(e.source_node_id), edge_type: e.edge_type })),
  }
})

const edgeDetail = computed(() => {
  const e = selectedEdge.value
  if (!e) return null
  return {
    edge_type: e.edge_type,
    source: nodeLabel(e.source),
    target: nodeLabel(e.target),
    relation_id: e.relation_id,
  }
})

/** 拓扑节点状态构成（星图右侧环图）。 */
const nodeStatusCounts = computed(() => {
  const total = graph.value?.nodes.length ?? 0
  const anomaly = anomalousIds.value.size
  const assessed = detectionResults.value.size
  return [
    { name: '异常节点', value: anomaly, itemStyle: { color: '#fb7185' } },
    { name: '正常节点', value: assessed - anomaly, itemStyle: { color: '#22d3ee' } },
    { name: '未判定', value: total - assessed, itemStyle: { color: '#94a3b8' } },
  ].filter((d) => d.value > 0)
})

const statusOption = computed<EChartsOption>(() => ({
  tooltip: { trigger: 'item', formatter: '{b}: {c} ({d}%)' },
  legend: { bottom: 0, itemWidth: 10, itemHeight: 10, textStyle: { fontSize: 11 } },
  series: [
    {
      type: 'pie',
      radius: ['54%', '76%'],
      center: ['50%', '42%'],
      label: { show: false },
      itemStyle: { borderColor: '#070b16', borderWidth: 2 },
      data: nodeStatusCounts.value,
    },
  ],
}))

async function renderCytoscape(token: number) {
  // loadGraph 已先将 graphLoading 置 false，图面板（含 .cy-canvas）此时已挂载；
  // 再 nextTick 确保模板 ref 绑定完成后创建 cytoscape 实例。
  await nextTick()
  if (token !== graphToken) return
  destroyCy()
  cyError.value = ''
  const el = cyContainer.value
  if (!el || !graph.value) return
  try {
    cy = cytoscape({
      container: el,
      elements: buildElements(),
      wheelSensitivity: 0.2,
      style: [
        {
          selector: 'node',
          style: {
            'background-color': '#0e7490',
            'background-opacity': 0.9,
            label: 'data(label)',
            color: '#c7d3e6',
            'text-valign': 'bottom',
            'text-halign': 'center',
            'text-margin-y': 8,
            'font-size': '12px',
            'text-wrap': 'wrap',
            'text-max-width': '160px',
            'border-width': 2,
            'border-color': '#22d3ee',
            'border-opacity': 0.9,
            width: 54,
            height: 54,
            'outline-width': 10,
            'outline-color': '#22d3ee',
            'outline-opacity': 0.22,
            'z-index': 1,
          },
        },
        {
          selector: 'node.unassessed',
          style: {
            'background-color': '#64748b',
            'border-color': '#94a3b8',
            'outline-color': '#94a3b8',
          },
        },
        {
          selector: 'node.anomaly',
          style: {
            'background-color': '#fb7185',
            'border-color': '#fecdd3',
            'border-width': 5,
            'border-opacity': 1,
            color: '#ffe4e6',
            'outline-width': 16,
            'outline-color': '#fb7185',
            'outline-opacity': 0.4,
          },
        },
        {
          selector: 'node.selected',
          style: {
            'border-color': '#fbbf24',
            'border-width': 6,
            'outline-width': 6,
            'outline-color': '#fbbf24',
            'outline-opacity': 0.6,
            'z-index': 10,
          },
        },
        {
          selector: 'edge',
          style: {
            width: 1.5,
            'line-color': '#33507a',
            'line-opacity': 0.85,
            'target-arrow-shape': 'triangle',
            'target-arrow-color': '#33507a',
            'curve-style': 'bezier',
            label: 'data(label)',
            'font-size': '10px',
            color: '#7b8aa5',
            'text-background-color': '#05070f',
            'text-background-opacity': 0.85,
            'text-background-padding': '2px',
            'z-index': 1,
          },
        },
        {
          selector: 'edge.selected',
          style: {
            width: 3,
            'line-color': '#fbbf24',
            'target-arrow-color': '#fbbf24',
            'z-index': 10,
          },
        },
      ],
      layout: {
        name: 'cose',
        animate: false,
        padding: 36,
        nodeRepulsion: 12000,
        idealEdgeLength: 120,
        componentSpacing: 100,
      },
    })
    applyHighlight()
    bindCyEvents()
    applySelection()
  } catch (e) {
    cyError.value = (e as Error).message || 'Cytoscape 渲染失败'
    destroyCy()
  }
}

async function loadGraph() {
  const token = ++graphToken
  ++runToken
  const id = selectedDatasetId.value
  stopPolling()
  building.value = false
  buildStatus.value = ''
  graphLoading.value = !!id
  graphNotFound.value = false
  graphError.value = ''
  cyError.value = ''
  detectionResults.value = new Map()
  selectedRunId.value = ''
  clearSelection()
  destroyCy()
  graph.value = null
  if (!id) return
  try {
    const res = await fetchGraph(id)
    if (token !== graphToken) return
    if (!res.found) {
      graphNotFound.value = true
      return
    }
    const labels = await loadEntityLabels(id)
    if (token !== graphToken) return
    entityLabels.value = labels
    graph.value = res.data
    graphLoading.value = false // 先结束加载态，使 v-else-if="graph" 图面板（含 .cy-canvas）挂载，再渲染画布
    await renderCytoscape(token)
  } catch (e) {
    if (token === graphToken) graphError.value = (e as Error).message
  } finally {
    if (token === graphToken) graphLoading.value = false
  }
}

function pollTask(taskId: string) {
  stopPolling()
  buildStatus.value = '图构建任务运行中…'
  const timer = window.setInterval(async () => {
    try {
      const t: TaskRun = await getTask(taskId)
      if (timer !== pollTimer) return
      if (TERMINAL.has(t.status)) {
        stopPolling()
        building.value = false
        if (t.status === 'SUCCEEDED' || t.status === 'PARTIAL_SUCCEEDED') {
          await loadGraph()
        } else if (t.status === 'FAILED') {
          buildStatus.value = ''
          graphError.value = t.error_summary || '图构建任务失败'
        } else {
          buildStatus.value = ''
          graphError.value = `图构建任务结束：${statusMeta(t.status).label}`
        }
      }
    } catch (e) {
      if (timer !== pollTimer) return
      stopPolling()
      building.value = false
      buildStatus.value = ''
      graphError.value = (e as Error).message
    }
  }, 1000)
  pollTimer = timer
}

async function onBuildGraph() {
  const id = selectedDatasetId.value
  if (!id || building.value) return
  const token = graphToken
  building.value = true
  buildStatus.value = '已触发图构建…'
  graphError.value = ''
  try {
    const created = await buildGraph(id)
    if (token !== graphToken) return
    pollTask(created.task.task_id)
  } catch (e) {
    if (token !== graphToken) return
    building.value = false
    buildStatus.value = ''
    graphError.value = (e as Error).message
  }
}

function onDatasetChange(id: string) {
  selectedDatasetId.value = id
  loadGraph()
}

async function onSelectRun(runId: string) {
  const token = ++runToken
  const snapshot = graph.value
  selectedRunId.value = runId
  graphError.value = ''
  detectionResults.value = new Map()
  applyHighlight()
  if (!runId || !snapshot) return
  try {
    const res = await getRunResults(runId)
    if (token !== runToken || snapshot !== graph.value) return
    const nodeIds = new Set(snapshot.nodes.map((node) => node.entity_id))
    const byNode = new Map<string, DetectionResult>()
    for (const r of res.items) {
      if (!r.subject_id || !nodeIds.has(r.subject_id)) continue
      if (r.predicted_label !== 'ANOMALOUS' && r.predicted_label !== 'NORMAL') continue
      // 任一窗口异常即高亮，详情展示异常窗口中分数最高的一条。
      const previous = byNode.get(r.subject_id)
      if (previous?.predicted_label === 'ANOMALOUS' && r.predicted_label !== 'ANOMALOUS') continue
      if (previous?.predicted_label === r.predicted_label &&
          (previous.anomaly_score ?? -Infinity) >= (r.anomaly_score ?? -Infinity)) continue
      byNode.set(r.subject_id, r)
    }
    detectionResults.value = byNode
    applyHighlight()
  } catch (e) {
    if (token !== runToken || snapshot !== graph.value) return
    graphError.value = (e as Error).message
  }
}

onMounted(async () => {
  const token = graphToken
  await Promise.all([loadDatasets(), loadDetectionRuns()])
  if (token === graphToken && selectedDatasetId.value) {
    await loadGraph()
  }
})
</script>

<template>
  <section>
    <h2 class="page-title">业务拓扑</h2>
    <p class="page-sub">
      基于数据集的服务依赖关系渲染拓扑图；节点显示实体可读名称，边显示关系类型。可选关联一次异常检测运行，将异常实体高亮显示。
    </p>

    <div class="panel">
      <div class="row">
        <label>
          数据集
          <select :value="selectedDatasetId" @change="onDatasetChange(($event.target as HTMLSelectElement).value)">
            <option value="">（请选择）</option>
            <option v-for="d in datasets" :key="d.dataset_version_id" :value="d.dataset_version_id">
              {{ d.dataset_name }} · {{ shortId(d.dataset_version_id) }}
            </option>
          </select>
        </label>
        <label v-if="graph">
          检测运行（异常高亮）
          <select :value="selectedRunId" @change="onSelectRun(($event.target as HTMLSelectElement).value)">
            <option value="">（不高亮）</option>
            <option v-for="r in filteredRuns" :key="r.detection_run_id" :value="r.detection_run_id">
              {{ shortId(r.detection_run_id) }} · {{ r.detector_key || 'detector' }}
            </option>
          </select>
        </label>
        <span v-if="buildStatus" class="muted">{{ buildStatus }}</span>
      </div>
      <p v-if="graphError" class="err">{{ graphError }}</p>
    </div>

    <div v-if="graphLoading" class="panel"><p class="muted">加载拓扑中…</p></div>

    <div v-else-if="graphNotFound" class="panel">
      <h3>暂无图快照</h3>
      <p class="muted">该数据集尚未构建服务拓扑图，点击下方按钮触发构建，完成后将自动刷新出图。</p>
      <div class="row">
        <button @click="onBuildGraph" :disabled="building">{{ building ? '构建中…' : '触发图构建' }}</button>
        <span v-if="buildStatus" class="muted">{{ buildStatus }}</span>
      </div>
    </div>

    <div v-else-if="graph" class="panel">
      <div class="panel-head">
        <h3>拓扑画布</h3>
        <span class="muted">
          节点 {{ graph.node_count }} / 边 {{ graph.edge_count }}
          <span v-if="anomalousIds.size" class="badge badge-red">异常 {{ anomalousIds.size }}</span>
        </span>
      </div>
      <div class="topo-wrap">
        <div class="topo-main">
          <div v-if="cyError" class="panel err-panel">
            <p class="err">拓扑图渲染失败：{{ cyError }}</p>
            <p class="muted">请检查 cytoscape 依赖是否正确安装，或刷新页面重试。页面其余功能不受影响。</p>
          </div>
          <div v-else ref="cyContainer" class="cy-canvas"></div>
        </div>
        <div class="topo-side">
          <h4>节点状态构成</h4>
          <BaseChart v-if="nodeStatusCounts.length" :option="statusOption" :height="200" />
          <div v-else class="chart-empty">暂无节点</div>
          <div class="legend">
            <span class="legend-item"><i class="dot dot-unassessed"></i>未判定</span>
            <span class="legend-item"><i class="dot dot-normal"></i>正常节点</span>
            <span class="legend-item"><i class="dot dot-anomaly"></i>异常节点（红移脉冲）</span>
            <span class="legend-item"><i class="dot dot-selected"></i>选中节点/边（金框）</span>
          </div>
        </div>
      </div>

      <div class="detail-panel">
        <template v-if="nodeDetail">
          <div class="detail-head">
            <h4>节点详情</h4>
            <span v-if="!nodeDetail.detection" class="badge">未判定</span>
            <span v-else :class="['badge', nodeDetail.isAnomaly ? 'badge-red' : 'badge-green']">
              {{ nodeDetail.isAnomaly ? '异常' : '正常' }}
            </span>
          </div>
          <div class="kv"><span class="k">名称</span><span>{{ nodeDetail.label }}</span></div>
          <div class="kv"><span class="k">节点类型</span><span>{{ nodeDetail.node_type || '—' }}</span></div>
          <div class="kv"><span class="k">内部 ID</span><span class="mono">{{ nodeDetail.entity_id || '—' }}</span></div>
          <template v-if="nodeDetail.detection">
            <p class="muted">任一时间窗异常即标为异常。下方显示该标签下异常分数最高的时间窗。</p>
            <div class="kv"><span class="k">预测标签</span><span>{{ nodeDetail.detection.predicted_label || '—' }}</span></div>
            <div class="kv"><span class="k">原始分数</span><span>{{ nodeDetail.detection.raw_score ?? '—' }}</span></div>
            <div class="kv"><span class="k">异常分数</span><span>{{ nodeDetail.detection.anomaly_score ?? '—' }}</span></div>
            <div class="kv">
              <span class="k">时间窗</span>
              <span class="mono">{{ nodeDetail.detection.start_time }} ~ {{ nodeDetail.detection.end_time }}</span>
            </div>
          </template>
          <template v-if="nodeDetail.outEdges.length">
            <h5 class="detail-sub">调用（出边）</h5>
            <table class="tbl">
              <thead>
                <tr><th>目标节点</th><th>关系类型</th></tr>
              </thead>
              <tbody>
                <tr v-for="(e, i) in nodeDetail.outEdges" :key="'out' + i">
                  <td>{{ e.target }}</td>
                  <td>{{ e.edge_type || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </template>
          <template v-if="nodeDetail.inEdges.length">
            <h5 class="detail-sub">被调用（入边）</h5>
            <table class="tbl">
              <thead>
                <tr><th>来源节点</th><th>关系类型</th></tr>
              </thead>
              <tbody>
                <tr v-for="(e, i) in nodeDetail.inEdges" :key="'in' + i">
                  <td>{{ e.source }}</td>
                  <td>{{ e.edge_type || '—' }}</td>
                </tr>
              </tbody>
            </table>
          </template>
        </template>
        <template v-else-if="edgeDetail">
          <div class="detail-head"><h4>边详情</h4></div>
          <div class="kv"><span class="k">关系类型</span><span>{{ edgeDetail.edge_type || '—' }}</span></div>
          <div class="kv"><span class="k">源节点</span><span>{{ edgeDetail.source }}</span></div>
          <div class="kv"><span class="k">目标节点</span><span>{{ edgeDetail.target }}</span></div>
          <div v-if="edgeDetail.relation_id" class="kv">
            <span class="k">关系 ID</span><span class="mono">{{ edgeDetail.relation_id }}</span>
          </div>
        </template>
        <p v-else class="muted">点击画布中的节点或边查看详情；点击空白处取消选择。</p>
      </div>
    </div>

    <div v-else-if="!selectedDatasetId" class="panel">
      <p class="muted">请选择一个数据集以查看业务拓扑。</p>
    </div>
  </section>
</template>

<style scoped>
.page-title { margin: 0 0 4px; font-size: 22px; font-weight: 700; color: #111827; }
.page-sub { margin: 0 0 18px; font-size: 13px; color: #6b7280; }
.panel-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.panel-head h3 { margin: 0; border-left: 3px solid #2563eb; padding-left: 10px; }
.cy-canvas { height: 520px; width: 100%; border: 1px solid #e5e7eb; border-radius: 6px; background: #fafbfc; }
.topo-wrap { display: flex; gap: 16px; align-items: stretch; }
.topo-main { flex: 1; min-width: 0; }
.topo-side { width: 250px; flex-shrink: 0; padding-left: 16px; border-left: 1px dashed rgba(148, 163, 184, 0.16); }
.topo-side h4 { margin: 0 0 4px; font-size: 14px; color: #c7d3e6; }
.legend { display: flex; gap: 18px; margin-top: 10px; font-size: 13px; color: #374151; flex-wrap: wrap; }
.topo-side .legend { flex-direction: column; gap: 8px; }
.legend-item { display: inline-flex; align-items: center; gap: 6px; }
.dot { display: inline-block; width: 12px; height: 12px; border-radius: 50%; border: 2px solid #67e8f9; background: #0e7490; }
.dot-unassessed { background: #64748b; border-color: #94a3b8; }
.dot-anomaly { background: #fb7185; border-color: #fecdd3; border-width: 3px; }
.dot-selected { background: #fbbf24; border-color: #fde68a; border-width: 3px; }
.err-panel { background: #fef2f2; border-color: #fecaca; }
.detail-panel { margin-top: 14px; padding-top: 12px; border-top: 1px dashed #e5e7eb; }
.detail-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 4px; }
.detail-head h4 { margin: 0; font-size: 15px; color: #111827; }
.detail-sub { margin: 12px 0 2px; font-size: 13px; color: #374151; }
</style>
