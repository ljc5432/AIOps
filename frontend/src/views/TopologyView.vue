<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import TopologyCanvas from '../components/topology/TopologyCanvas.vue'
import TopologyIcon from '../components/topology/TopologyIcon.vue'
import { authHeaders, http } from '../api/client'
import {
  buildGraph,
  listDatasets,
  type DatasetVersion,
  type GraphSnapshot,
} from '../api/datasets'
import { getRunResults, listRuns, type DetectionResult, type DetectionRun } from '../api/detection'
import { startTaskPolling } from '../utils/taskPolling'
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
const graphLoading = ref(true)
const graphError = ref('')
const runError = ref('')
const runLoading = ref(false)
const query = ref('')
const canvas = ref<InstanceType<typeof TopologyCanvas> | null>(null)

const building = ref(false)
const buildStatus = ref('')
const interruptedTaskId = ref('')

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

let cancelPolling: (() => void) | null = null
let graphToken = 0
let runToken = 0

function stopPolling() { cancelPolling?.(); cancelPolling = null }

onUnmounted(() => {
  ++graphToken
  ++runToken
  stopPolling()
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
 * 快照可能只标注 ENTITY；用同一数据集的实体映射补充名称和实际类型。
 */
async function loadEntityLabels(id: string) {
  const map = new Map<string, string>()
  const types = new Map<string, string>()
  try {
    const res = await http<{ total: number; items: EntityMappingItem[] }>(
      `/api/datasets/${id}/entities`,
    )
    for (const it of res.items || []) {
      if (it.entity_id && it.external_entity_id) {
        map.set(it.entity_id, it.external_entity_id)
      }
      if (it.entity_id && it.entity_type) types.set(it.entity_id, it.entity_type)
    }
  } catch {
    /* 实体映射不可用时回退为 entity_id */
  }
  return { labels: map, types }
}

function nodeLabel(eid: string | null): string {
  if (!eid) return '—'
  return entityLabels.value.get(eid) ?? eid
}

function clearSelection() {
  selectedNode.value = null
  selectedEdge.value = null
}

const nodeDetail = computed(() => {
  const n = selectedNode.value
  if (!n) return null
  const eid = n.entity_id
  const det = eid ? detectionResults.value.get(eid) : undefined
  const edges = graph.value?.edges ?? []
  return {
    label: nodeLabel(eid),
    state: nodeState(eid || ''),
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
      .map((e) => ({ id: e.target_node_id, target: nodeLabel(e.target_node_id), edge_type: e.edge_type })),
    inEdges: edges
      .filter((e) => e.target_node_id === eid)
      .map((e) => ({ id: e.source_node_id, source: nodeLabel(e.source_node_id), edge_type: e.edge_type })),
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
    sourceId: e.source, targetId: e.target,
  }
})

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
  runError.value = ''
  runLoading.value = false
  query.value = ''
  detectionResults.value = new Map()
  selectedRunId.value = ''
  clearSelection()
  graph.value = null
  if (!id) return
  try {
    const res = await fetchGraph(id)
    if (token !== graphToken) return
    if (!res.found) {
      graphNotFound.value = true
      return
    }
    const mapping = await loadEntityLabels(id)
    if (token !== graphToken) return
    entityLabels.value = mapping.labels
    graph.value = {
      ...res.data,
      nodes: res.data.nodes.map(node => ({
        ...node,
        node_type: (!node.node_type || node.node_type === 'ENTITY') && node.entity_id
          ? mapping.types.get(node.entity_id) || node.node_type : node.node_type,
      })),
    }
    graphLoading.value = false
  } catch (e) {
    if (token === graphToken) graphError.value = (e as Error).message
  } finally {
    if (token === graphToken) graphLoading.value = false
  }
}

function pollTask(taskId: string) {
  stopPolling()
  interruptedTaskId.value = ''
  building.value = true
  buildStatus.value = '图构建任务运行中…'
  cancelPolling = startTaskPolling(taskId, async (task) => {
    if (!TERMINAL.has(task.status)) return
    stopPolling()
    building.value = false
    if (task.status === 'SUCCEEDED' || task.status === 'PARTIAL_SUCCEEDED') {
      await loadGraph()
    } else {
      buildStatus.value = ''
      graphError.value = task.error_summary || `图构建任务结束：${statusMeta(task.status).label}`
    }
  }, (error) => {
    stopPolling()
    building.value = false
    buildStatus.value = ''
    interruptedTaskId.value = taskId
    graphError.value = error.message + '；任务已受理，请继续查询进度。'
  })
}

async function onBuildGraph() {
  const id = selectedDatasetId.value
  if (!id || building.value) return
  if (interruptedTaskId.value) { pollTask(interruptedTaskId.value); return }
  const token = graphToken
  building.value = true
  buildStatus.value = '已触发图构建…'
  graphError.value = ''
  try {
    const created = await buildGraph(id)
    if (token !== graphToken) return
    if (!created.task) throw new Error('构图响应缺少任务，请在任务中心检查状态')
    pollTask(created.task.task_id)
  } catch (e) {
    if (token !== graphToken) return
    building.value = false
    buildStatus.value = ''
    graphError.value = (e as Error).message
  }
}

function onDatasetChange(id: string) {
  interruptedTaskId.value = ''
  selectedDatasetId.value = id
  loadGraph()
}

async function onSelectRun(runId: string) {
  const token = ++runToken
  const snapshot = graph.value
  selectedRunId.value = runId
  runError.value = ''
  runLoading.value = !!runId && !!snapshot
  detectionResults.value = new Map()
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
  } catch (e) {
    if (token !== runToken || snapshot !== graph.value) return
    runError.value = (e as Error).message
  } finally {
    if (token === runToken) runLoading.value = false
  }
}

onMounted(async () => {
  const token = graphToken
  await Promise.all([loadDatasets(), loadDetectionRuns()])
  if (token === graphToken && selectedDatasetId.value) {
    await loadGraph()
  } else if (token === graphToken) graphLoading.value = false
})

const nodeEntries = computed(() => (graph.value?.nodes || []).map((node, index) => {
  const id = node.entity_id || `node_${index}`
  return { ...node, id, label: nodeLabel(id), state: nodeState(id) }
}).sort((a, b) => a.label.localeCompare(b.label)))
const matchingEntries = computed(() => nodeEntries.value.filter(node => node.label.toLocaleLowerCase().includes(query.value.trim().toLocaleLowerCase())))
const counts = computed(() => {
  const anomaly = nodeEntries.value.filter(node => node.state.key === 'anomaly').length
  const normal = nodeEntries.value.filter(node => node.state.key === 'normal').length
  return { anomaly, normal, unassessed: nodeEntries.value.length - anomaly - normal, total: nodeEntries.value.length }
})
function typeLabel(type: string | null) {
  return ({ SERVICE: '应用服务', DATABASE: '数据库', HOST: '主机', CONTAINER: '容器' } as Record<string, string>)[type?.toUpperCase() || ''] || type || '未知类型'
}
function relationLabel(type: string | null) {
  return ({ CALLS: '服务调用', USES_DATABASE: '数据库依赖', DEPENDS_ON: '依赖' } as Record<string, string>)[type || ''] || type || '未标注关系'
}
function nodeState(id: string) {
  const label = detectionResults.value.get(id)?.predicted_label
  return label === 'ANOMALOUS' ? { key: 'anomaly', label: '异常' } : label === 'NORMAL' ? { key: 'normal', label: '正常' } : { key: 'unassessed', label: '未判定' }
}
function score(value: number | null | undefined) { return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(4) : '—' }
function selectNode(id: string) { selectedNode.value = graph.value?.nodes.find(n => n.entity_id === id) || { entity_id: id, node_type: null }; selectedEdge.value = null }
function inspectNode(id: string) { selectNode(id); canvas.value?.focusNode(id) }
function selectEdge(index: number) {
  const edge = graph.value?.edges[index]
  if (!edge) return
  selectedNode.value = null
  selectedEdge.value = { cyId: `edge_${index}`, source: edge.source_node_id, target: edge.target_node_id, edge_type: edge.edge_type, relation_id: edge.relation_id }
}
</script>

<template>
  <section class="topology-page" @keydown.esc="clearSelection">
    <header class="topology-heading"><div><p class="page-eyebrow"><TopologyIcon name="graph" :size="14" />SERVICE TOPOLOGY</p><h2>业务拓扑</h2><p class="heading-description">看清服务依赖，沿调用关系定位异常线索。</p></div><div v-if="graph" class="snapshot-indicator"><span></span>拓扑快照已载入</div></header>
    <div class="topology-context">
      <label><span>数据集</span><select :value="selectedDatasetId" aria-label="拓扑数据集" @change="onDatasetChange(($event.target as HTMLSelectElement).value)"><option value="">选择数据集</option><option v-for="dataset in datasets" :key="dataset.dataset_version_id" :value="dataset.dataset_version_id">{{ dataset.dataset_name }}{{ dataset.version ? ` · ${dataset.version}` : '' }}</option></select></label>
      <label><span>叠加检测结果</span><select :value="selectedRunId" :disabled="!graph" aria-label="叠加检测结果" @change="onSelectRun(($event.target as HTMLSelectElement).value)"><option value="">不叠加 · 全部未判定</option><option v-for="run in filteredRuns" :key="run.detection_run_id" :value="run.detection_run_id">{{ run.detector_key || '检测运行' }} · {{ shortId(run.detection_run_id) }}</option></select></label>
      <div class="context-note"><TopologyIcon name="info" :size="15" /><span>{{ runLoading ? '正在读取检测结果…' : selectedRunId && !runError ? '任一时间窗异常，节点即标记为异常' : '选择检测运行后显示节点状态' }}</span></div>
    </div>
    <div v-if="graphError || runError" class="topology-error" role="alert"><TopologyIcon name="info" /><span>{{ graphError || runError }}</span><button v-if="interruptedTaskId" type="button" @click="pollTask(interruptedTaskId)">继续查询已受理任务</button><button v-else-if="graphError && selectedDatasetId" type="button" @click="loadGraph">重新加载</button></div>
    <div v-if="graphLoading" class="topology-placeholder" role="status"><span class="loading-line"></span><h3>正在读取服务拓扑</h3><p>加载节点、依赖关系与实体名称…</p></div>
    <div v-else-if="graphNotFound" class="topology-placeholder"><TopologyIcon name="graph" :size="34" /><h3>这个数据集还没有拓扑快照</h3><p>根据已导入的数据构建节点与依赖关系，完成后会自动显示。</p><button class="primary-action" type="button" :disabled="building" @click="onBuildGraph">{{ building ? '构建中…' : '构建服务拓扑' }}</button><p v-if="buildStatus" role="status">{{ buildStatus }}</p></div>
    <div v-else-if="graph" class="topology-workspace">
      <div class="canvas-column"><div class="workspace-heading"><h3>服务依赖图</h3><div><span><b>{{ graph.nodes.length }}</b> 个实体</span><i></i><span><b>{{ graph.edges.length }}</b> 条依赖</span></div></div><TopologyCanvas ref="canvas" v-model:query="query" :graph="graph" :labels="entityLabels" :results="detectionResults" :selected-node="selectedNode?.entity_id || null" :selected-edge="selectedEdge ? Number(selectedEdge.cyId.slice(5)) : null" @select-node="selectNode" @select-edge="selectEdge" @clear-selection="clearSelection" /></div>
      <aside class="topology-inspector" aria-label="拓扑详情">
        <template v-if="nodeDetail">
          <header class="inspector-heading"><span>实体详情</span><button type="button" aria-label="关闭节点详情" @click="clearSelection"><TopologyIcon name="close" :size="16" /></button></header>
          <div class="entity-overview"><div :class="['entity-icon', nodeDetail.state.key]"><TopologyIcon :name="nodeDetail.node_type === 'DATABASE' ? 'database' : 'service'" :size="23" /></div><h3>{{ nodeDetail.label }}</h3><p>{{ typeLabel(nodeDetail.node_type) }}<span :class="['node-state', nodeDetail.state.key]"><i></i>{{ nodeDetail.state.label }}</span></p></div>
          <div v-if="nodeDetail.detection" class="assessment-card"><span>最高分时间窗</span><strong>{{ score(nodeDetail.detection.anomaly_score) }}<small>异常分数</small></strong><p>原始分数 <b>{{ score(nodeDetail.detection.raw_score) }}</b></p></div>
          <p v-else class="inspector-note">{{ runLoading ? '正在读取节点检测状态。' : selectedRunId ? '本次检测没有该节点的有效判定结果。' : '尚未叠加检测结果，该节点为未判定状态。' }}</p>
          <div class="dependency-section"><h4>依赖的实体 <span>{{ nodeDetail.outEdges.length }}</span></h4><div v-if="!nodeDetail.outEdges.length" class="empty-dependency">没有出向依赖</div><button v-for="(edge, i) in nodeDetail.outEdges" :key="`out-${i}`" class="dependency-item" type="button" :disabled="!edge.id" @click="inspectNode(edge.id!)"><TopologyIcon name="arrow" :size="14" /><span><strong>{{ edge.target }}</strong><small>{{ relationLabel(edge.edge_type) }}</small></span><span class="dependency-jump">↗</span></button></div>
          <div class="dependency-section"><h4>被哪些实体依赖 <span>{{ nodeDetail.inEdges.length }}</span></h4><div v-if="!nodeDetail.inEdges.length" class="empty-dependency">没有入向依赖</div><button v-for="(edge, i) in nodeDetail.inEdges" :key="`in-${i}`" class="dependency-item" type="button" :disabled="!edge.id" @click="inspectNode(edge.id!)"><TopologyIcon name="arrow" :size="14" /><span><strong>{{ edge.source }}</strong><small>{{ relationLabel(edge.edge_type) }}</small></span><span class="dependency-jump">↗</span></button></div>
          <details class="technical-details"><summary>查看标识与时间窗</summary><dl><dt>实体 ID</dt><dd>{{ nodeDetail.entity_id }}</dd><dt>节点类型</dt><dd>{{ nodeDetail.node_type || '—' }}</dd><template v-if="nodeDetail.detection"><dt>预测标签</dt><dd>{{ nodeDetail.detection.predicted_label }}</dd><dt>时间窗起点</dt><dd>{{ nodeDetail.detection.start_time }}</dd><dt>时间窗终点</dt><dd>{{ nodeDetail.detection.end_time }}</dd></template></dl></details>
          <button class="back-to-list" type="button" @click="clearSelection">返回实体列表 <TopologyIcon name="arrow" :size="14" /></button>
        </template>
        <template v-else-if="edgeDetail">
          <header class="inspector-heading"><span>依赖详情</span><button type="button" aria-label="关闭依赖详情" @click="clearSelection"><TopologyIcon name="close" :size="16" /></button></header>
          <div class="edge-overview"><span class="entity-icon"><TopologyIcon name="link" :size="23" /></span><h3>{{ relationLabel(edgeDetail.edge_type) }}</h3><p>{{ edgeDetail.edge_type || '未标注类型' }}</p></div>
          <div class="relation-endpoints"><span>调用方</span><button type="button" :disabled="!edgeDetail.sourceId" @click="inspectNode(edgeDetail.sourceId!)">{{ edgeDetail.source }}</button><TopologyIcon name="arrow" /><span>依赖方</span><button type="button" :disabled="!edgeDetail.targetId" @click="inspectNode(edgeDetail.targetId!)">{{ edgeDetail.target }}</button></div>
          <details class="technical-details"><summary>查看关系标识</summary><dl><dt>关系 ID</dt><dd>{{ edgeDetail.relation_id || '—' }}</dd></dl></details>
          <button class="back-to-list" type="button" @click="clearSelection">返回实体列表 <TopologyIcon name="arrow" :size="14" /></button>
        </template>
        <template v-else>
          <header class="inspector-heading"><span>拓扑概况</span><TopologyIcon name="graph" :size="16" /></header>
          <div class="status-overview"><span>节点检测状态</span><strong>{{ counts.total }}<small>个实体</small></strong><div v-if="counts.total" class="status-distribution" role="img" :aria-label="`正常 ${counts.normal}，异常 ${counts.anomaly}，未判定 ${counts.unassessed}`"><i class="normal" :style="{ flexGrow: counts.normal }"></i><i class="anomaly" :style="{ flexGrow: counts.anomaly }"></i><i class="unassessed" :style="{ flexGrow: counts.unassessed }"></i></div><div class="status-counts"><span><i class="state-dot normal"></i>正常<b>{{ counts.normal }}</b></span><span><i class="state-dot anomaly"></i>异常<b>{{ counts.anomaly }}</b></span><span><i class="state-dot unassessed"></i>未判定<b>{{ counts.unassessed }}</b></span></div></div>
          <div class="entity-list-heading"><h4>{{ query.trim() ? '匹配实体' : '全部实体' }}</h4><span>{{ matchingEntries.length }}</span></div>
          <div class="entity-list"><button v-for="node in matchingEntries" :key="node.id" class="entity-list-item" type="button" :title="node.label" @click="inspectNode(node.id)"><TopologyIcon :name="node.node_type === 'DATABASE' ? 'database' : 'service'" :size="17" /><span>{{ node.label }}</span><i :class="['state-dot', node.state.key]" :aria-label="node.state.label"></i></button><p v-if="!matchingEntries.length" class="empty-dependency">没有匹配的实体</p></div>
          <p class="inspector-note">点击节点或依赖线查看详情。异常仅表示检测结果，不代表根因结论。</p>
          <details class="technical-details snapshot-details"><summary>快照信息</summary><dl><dt>快照 ID</dt><dd>{{ graph.graph_snapshot_id }}</dd><dt>创建时间</dt><dd>{{ graph.created_at }}</dd></dl></details>
        </template>
      </aside>
    </div>
    <div v-else-if="!selectedDatasetId && !graphError" class="topology-placeholder"><TopologyIcon name="graph" :size="34" /><h3>选择一个数据集开始</h3><p>拓扑会显示其中的实体及有向依赖关系。</p></div>
  </section>
</template>

<style scoped src="../topology.css"></style>
