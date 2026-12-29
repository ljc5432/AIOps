<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import cytoscape from 'cytoscape'
import type { GraphSnapshot } from '../../api/datasets'
import type { DetectionResult } from '../../api/detection'
import { dependencyLayout } from '../../utils/topologyLayout'
import TopologyIcon from './TopologyIcon.vue'

const props = defineProps<{
  graph: GraphSnapshot
  labels: Map<string, string>
  results: Map<string, DetectionResult>
  selectedNode: string | null
  selectedEdge: number | null
  query: string
}>()
const emit = defineEmits<{
  'select-node': [id: string]
  'select-edge': [index: number]
  'clear-selection': []
  'update:query': [value: string]
}>()

const container = ref<HTMLDivElement | null>(null)
const renderError = ref('')
const zoom = ref(100)
const layoutMode = ref('layered')
const showLabels = ref(false)
let cy: cytoscape.Core | null = null
let observer: ResizeObserver | null = null
let resizeFrame = 0
const normalizedQuery = computed(() => props.query.trim().toLocaleLowerCase())
const matches = computed(() => props.graph.nodes.map((n, i) => n.entity_id || `node_${i}`)
  .filter(id => !normalizedQuery.value || (props.labels.get(id) || id).toLocaleLowerCase().includes(normalizedQuery.value)))

function xml(value: string) {
  return value.replace(/[<>&"']/g, char => ({ '<': '&lt;', '>': '&gt;', '&': '&amp;', '"': '&quot;', "'": '&apos;' })[char]!)
}

function relationCaption(type: string | null) {
  const label = ({ CALLS: '服务调用', USES_DATABASE: '数据库依赖', DEPENDS_ON: '依赖' } as Record<string, string>)[type || ''] || type || '依赖'
  return [...label].length > 8 ? [...label].slice(0, 7).join('') + '…' : label
}

function artwork(id: string, type: string) {
  const name = props.labels.get(id) || id
  const result = props.results.get(id)
  const state = result?.predicted_label === 'ANOMALOUS' ? 'anomaly' : result?.predicted_label === 'NORMAL' ? 'normal' : 'unassessed'
  const color = state === 'anomaly' ? '#f393aa' : state === 'normal' ? '#65d4b1' : '#94a9c6'
  const caption = state === 'anomaly' ? '异常' : state === 'normal' ? '正常' : '未判定'
  const database = type.toUpperCase() === 'DATABASE'
  const outgoing = props.graph.edges.filter(e => e.source_node_id === id).length
  const incoming = props.graph.edges.filter(e => e.target_node_id === id).length
  const title = [...name].length > 18 ? [...name].slice(0, 17).join('') + '…' : name
  const icon = database
    ? '<ellipse cx="25" cy="21" rx="8" ry="3"/><path d="M17 21v13c0 4 16 4 16 0V21m-16 6c0 4 16 4 16 0"/>'
    : '<rect x="17" y="17" width="17" height="9" rx="2"/><rect x="17" y="29" width="17" height="9" rx="2"/><path d="M21 21.5h.01M21 33.5h.01m4-12h5m-5 12h5"/>'
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="184" height="88" viewBox="0 0 184 88">
    <g font-family="Segoe UI,Microsoft YaHei,sans-serif">
      <rect x="10" y="12" width="32" height="32" rx="8" fill="${color}" fill-opacity=".08"/>
      <g fill="none" stroke="${color}" stroke-width="1.3" stroke-linecap="round" stroke-linejoin="round">${icon}</g>
      <text x="51" y="27" fill="#e6edf7" font-size="12.5" font-weight="600">${xml(title)}</text>
      <text x="51" y="44" fill="#8b9db7" font-size="10.5">${xml(database ? '数据库' : type === 'SERVICE' ? '应用服务' : type || '未知类型')}</text>
      <path d="M13 56h158" stroke="#ffffff" stroke-opacity=".06"/>
      <circle cx="17" cy="72" r="3" fill="${color}"/>
      <text x="26" y="76" fill="${color}" font-size="11">${caption}</text>
      <text x="170" y="76" text-anchor="end" fill="#8294ae" font-size="10.5">入 ${incoming} · 出 ${outgoing}</text>
    </g></svg>`
  return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`
}

function elements(): cytoscape.ElementDefinition[] {
  const nodes = props.graph.nodes.map((n, i) => ({ data: { id: n.entity_id || `node_${i}`, type: n.node_type || '' } }))
  const valid = new Set(nodes.map(n => n.data.id))
  return [...nodes, ...props.graph.edges.flatMap((e, index) =>
    e.source_node_id && e.target_node_id && valid.has(e.source_node_id) && valid.has(e.target_node_id)
      ? [{ data: { id: `edge_${index}`, source: e.source_node_id, target: e.target_node_id, label: relationCaption(e.edge_type), index } }]
      : [])]
}

function updateAppearance() {
  if (!cy) return
  cy.batch(() => {
    cy!.nodes().forEach(node => {
      const state = props.results.get(node.id())?.predicted_label
      node.data('artwork', artwork(node.id(), node.data('type')))
      node.toggleClass('anomaly', state === 'ANOMALOUS')
      node.toggleClass('normal', state === 'NORMAL')
    })
    updateFocus()
  })
}

function updateFocus() {
  if (!cy) return
  const matched = new Set(matches.value)
  const active = props.selectedNode ? cy.getElementById(props.selectedNode)
    : props.selectedEdge !== null ? cy.getElementById(`edge_${props.selectedEdge}`) : cy.collection()
  const neighborhood = props.selectedNode ? active.closedNeighborhood() : active.add(active.connectedNodes())
  cy.batch(() => {
    cy!.elements().removeClass('selected related dimmed labels')
    active.addClass('selected')
    neighborhood.edges().addClass('related')
    if (active.length) cy!.elements().difference(neighborhood).addClass('dimmed')
    if (normalizedQuery.value) {
      cy!.nodes().forEach(node => { node.toggleClass('dimmed', !matched.has(node.id())) })
      cy!.edges().forEach(edge => { edge.toggleClass('dimmed', !matched.has(edge.source().id()) && !matched.has(edge.target().id())) })
    }
    if (showLabels.value) cy!.edges().addClass('labels')
  })
}

function fitView() {
  if (!cy || !cy.nodes().length) return
  cy.resize()
  cy.fit(undefined, 40)
  if (cy.zoom() > 1.15) { cy.zoom(1.15); cy.center() }
}

function relayout() {
  if (!cy) return
  if (layoutMode.value === 'layered') {
    const positions = dependencyLayout(cy.nodes().map(node => node.id()), cy.edges().map(edge => ({ source: edge.source().id(), target: edge.target().id() })))
    cy.layout({ name: 'preset', positions: Object.fromEntries(positions), fit: false, animate: false }).run()
  } else {
    cy.layout({ name: 'cose', fit: false, animate: false, randomize: false, nodeRepulsion: 8000, idealEdgeLength: 80, gravity: 0.8, componentSpacing: 100, nodeDimensionsIncludeLabels: true }).run()
    const bounds = cy.nodes().boundingBox()
    if (bounds.h > bounds.w && cy.width() > cy.height()) {
      cy.nodes().positions(node => ({ x: node.position('y'), y: -node.position('x') }))
    }
  }
  cy.edges().style('curve-style', layoutMode.value === 'layered' ? 'taxi' : 'bezier')
  fitView()
}

function changeZoom(factor: number) {
  if (!cy) return
  cy.zoom({ level: Math.min(cy.maxZoom(), Math.max(cy.minZoom(), cy.zoom() * factor)), renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } })
}

function focusNode(id: string) {
  if (!cy) return
  const node = cy.getElementById(id)
  if (!node.length) return
  const { x, y } = node.renderedPosition()
  if (x < 100 || x > cy.width() - 100 || y < 60 || y > cy.height() - 60) cy.center(node)
}

function selectMatch() {
  const first = matches.value[0]
  if (!first) return
  emit('select-node', first)
  focusNode(first)
}

function resetView() {
  emit('update:query', '')
  emit('clear-selection')
  layoutMode.value = 'layered'
  showLabels.value = false
  relayout()
}

onMounted(async () => {
  await nextTick()
  if (!container.value) return
  try {
    cy = cytoscape({
      container: container.value, elements: elements(), layout: { name: 'preset' },
      minZoom: 0.12, maxZoom: 2.5, wheelSensitivity: 0.18, boxSelectionEnabled: false,
      autounselectify: true,
      style: [
        { selector: 'node', style: { shape: 'round-rectangle', width: 184, height: 88, 'background-color': '#152033', 'background-image': 'data(artwork)', 'background-width': '100%', 'background-height': '100%', 'border-width': 1, 'border-color': '#34445f', 'overlay-opacity': 0 } },
        { selector: 'node.normal', style: { 'background-color': '#13282a', 'border-color': '#356153' } },
        { selector: 'node.anomaly', style: { 'background-color': '#2a1d2b', 'border-color': '#9c5267' } },
        { selector: 'edge', style: { width: 1.6, 'line-color': '#465975', 'target-arrow-shape': 'triangle', 'target-arrow-color': '#607898', 'arrow-scale': 0.85, 'curve-style': 'taxi', 'taxi-direction': 'rightward', 'taxi-turn': '50%', 'taxi-turn-min-distance': 18, 'line-opacity': 0.9, label: '', 'font-size': 10, color: '#a5b7ce', 'text-background-color': '#101a2b', 'text-background-opacity': 1, 'text-background-padding': '4px', 'text-margin-y': -10, 'overlay-opacity': 0 } },
        { selector: 'edge.labels, edge.related, edge.selected', style: { label: 'data(label)' } },
        { selector: 'edge.related', style: { width: 2, 'line-color': '#71a9d7', 'target-arrow-color': '#71a9d7', 'z-index': 3 } },
        { selector: 'node.selected', style: { 'border-color': '#7cbbef', 'border-width': 2, 'outline-width': 4, 'outline-color': '#6fa9d8', 'outline-opacity': 0.14, 'z-index': 5 } },
        { selector: 'edge.selected', style: { width: 2.6, 'line-color': '#9bc9f0', 'target-arrow-color': '#9bc9f0', 'z-index': 5 } },
        { selector: '.dimmed', style: { opacity: 0.2 } },
      ],
    })
    cy.on('tap', 'node', event => emit('select-node', event.target.id()))
    cy.on('tap', 'edge', event => emit('select-edge', event.target.data('index')))
    cy.on('tap', event => { if (event.target === cy) emit('clear-selection') })
    cy.on('zoom', () => { zoom.value = Math.round((cy?.zoom() || 1) * 100) })
    updateAppearance()
    relayout()
    observer = new ResizeObserver(() => {
      cancelAnimationFrame(resizeFrame)
      resizeFrame = requestAnimationFrame(() => { cy?.resize(); fitView() })
    })
    observer.observe(container.value)
  } catch (error) {
    renderError.value = (error as Error).message
    cy?.destroy()
    cy = null
  }
})
watch(() => props.results, updateAppearance)
watch([() => props.selectedNode, () => props.selectedEdge, () => props.query, showLabels], updateFocus)
onUnmounted(() => { observer?.disconnect(); cancelAnimationFrame(resizeFrame); cy?.destroy(); cy = null })
defineExpose({ focusNode })
</script>

<template>
  <div class="topology-canvas-shell">
    <div class="canvas-toolbar">
      <label class="service-search"><TopologyIcon name="search" :size="16" /><input :value="query" aria-label="搜索拓扑服务" placeholder="搜索服务名称…" @input="emit('update:query', ($event.target as HTMLInputElement).value)" @keydown.enter.prevent="selectMatch" /><button v-if="query" type="button" aria-label="清除服务搜索" @click="emit('update:query', '')"><TopologyIcon name="close" :size="14" /></button></label>
      <div class="canvas-options">
        <select v-model="layoutMode" aria-label="拓扑布局" @change="relayout"><option value="layered">依赖布局</option><option value="free">自由布局</option></select>
        <label class="edge-label-toggle"><input v-model="showLabels" type="checkbox" />关系标签</label>
        <button class="reset-view" type="button" title="恢复依赖布局，清除搜索与选中状态" @click="resetView"><TopologyIcon name="reset" :size="15" />重置</button>
      </div>
    </div>
    <div class="canvas-stage">
      <div v-if="renderError" class="canvas-error" role="alert"><TopologyIcon name="info" :size="26" /><h3>拓扑图暂时无法绘制</h3><p>{{ renderError }}</p><p>可继续通过右侧服务列表查看节点与依赖信息。</p></div>
      <div v-else ref="container" class="topology-viewport" role="img" aria-label="交互式服务依赖图，节点和依赖详情也可通过服务列表访问" />
      <div v-if="!renderError" class="canvas-caption"><span class="caption-mark"></span>{{ layoutMode === 'layered' ? '服务依赖 · 从左向右' : '服务依赖 · 自由布局' }}</div>
      <div v-if="!renderError && query" class="search-summary" role="status">{{ matches.length ? `匹配 ${matches.length} 个节点 · Enter 定位` : '未找到匹配服务，请尝试其他名称' }}</div>
      <div v-if="!renderError && !graph.nodes.length" class="canvas-empty">此快照没有可显示的节点</div>
      <div v-if="!renderError" class="canvas-zoom"><button type="button" aria-label="放大拓扑" :disabled="zoom >= 250" @click="changeZoom(1.2)"><TopologyIcon name="plus" /></button><span aria-live="polite">{{ zoom }}%</span><button type="button" aria-label="缩小拓扑" :disabled="zoom <= 12" @click="changeZoom(1 / 1.2)"><TopologyIcon name="minus" /></button><i></i><button type="button" aria-label="适应画布" title="适应画布" @click="fitView"><TopologyIcon name="fit" /></button></div>
    </div>
    <footer class="canvas-footer"><span><i class="state-dot normal"></i>正常<i class="state-dot anomaly"></i>异常<i class="state-dot unassessed"></i>未判定</span><span>箭头指向依赖方 <b>·</b> 拖动节点 / 滚轮缩放</span></footer>
  </div>
</template>

<style scoped>
.topology-canvas-shell { min-width: 0; background: #0d1523; color-scheme: dark; }
.canvas-toolbar { min-height: 62px; padding: 13px 18px; display: flex; align-items: center; justify-content: space-between; gap: 12px; border-bottom: 1px solid #243046; background: #101a2b; }
.service-search { display: flex; align-items: center; gap: 8px; color: #7e93b0; width: 230px; min-width: 120px; }
.service-search input { width: 100%; min-width: 0; padding: 6px 0; border: 0; background: transparent; font-size: 12px; color: #d4dfed; border-radius: 2px; }
.service-search input::placeholder { color: #8193ad; }.service-search input:focus { box-shadow: none; outline: none; }
.service-search:focus-within { color: #9ccaf1; }
.canvas-options { display: flex; align-items: center; flex-shrink: 0; gap: 15px; }
.canvas-options select { padding: 5px 9px; font-size: 12px; border-color: #33415a; background: #162237; color: #b4c3d8; }
.canvas-options .edge-label-toggle { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: #93a7c2; white-space: nowrap; cursor: pointer; }.edge-label-toggle input { width: 13px; height: 13px; accent-color: #7ab7e8; margin: 0; }
.canvas-toolbar button,.canvas-zoom button { border: 0; background: transparent; color: #9fb2cb; box-shadow: none; padding: 5px; display: inline-flex; align-items: center; justify-content: center; gap: 5px; font-size: 12px; font-weight: 450; border-radius: 5px; }
.canvas-toolbar button:hover:not(:disabled),.canvas-zoom button:hover:not(:disabled) { background: #24344d; color: #e2efff; filter: none; box-shadow: none; }.canvas-toolbar button:focus-visible,.canvas-zoom button:focus-visible { outline: 2px solid #85b9e5; outline-offset: 2px; }
.canvas-stage { position: relative; overflow: hidden; background-color: #0c1422; background-image: radial-gradient(#34425a70 .8px, transparent .8px); background-size: 20px 20px; }
.topology-viewport { width: 100%; height: clamp(360px, 36vw, 560px); }
.canvas-caption { position: absolute; top: 18px; left: 20px; display: flex; align-items: center; gap: 7px; color: #8195b0; font-size: 11px; pointer-events: none; }.caption-mark { width: 6px; height: 6px; border: 1px solid #749cc7; transform: rotate(45deg); }
.search-summary { position: absolute; left: 20px; bottom: 20px; font-size: 12px; color: #c1d5ec; background: #1a2940; border: 1px solid #354d6e; border-radius: 6px; padding: 9px 12px; pointer-events: none; }
.canvas-zoom { position: absolute; bottom: 20px; right: 20px; display: flex; align-items: center; gap: 3px; padding: 5px; border-radius: 7px; border: 1px solid #334059; background: #152033f5; box-shadow: 0 5px 18px #0003; }.canvas-zoom button { padding: 5px; }.canvas-zoom span { color: #b6c6da; min-width: 40px; font-size: 11px; text-align: center; font-variant-numeric: tabular-nums; }.canvas-zoom i { width: 1px; height: 17px; background: #334059; margin: 0 4px; }
.canvas-footer { display: flex; align-items: center; justify-content: space-between; padding: 12px 20px; gap: 14px; border-top: 1px solid #233047; color: #8193ae; font-size: 11px; }.canvas-footer > span { display: inline-flex; align-items: center; gap: 7px; }.canvas-footer b { font-weight: 400; color: #465b79; margin: 0 3px; }
.state-dot { display: inline-block; width: 6px; height: 6px; border-radius: 50%; background: #8b9fb9; flex-shrink: 0; }.state-dot.normal { background: #65d4b1; }.state-dot.anomaly { background: #f393aa; }.state-dot + i { margin-left: 8px; }
.canvas-error,.canvas-empty { min-height: 420px; display: flex; align-items: center; justify-content: center; flex-direction: column; color: #a6bad2; gap: 9px; padding: 35px; text-align: center; }.canvas-error h3 { margin: 0; font-size: 16px; }.canvas-error p { margin: 0; font-size: 12px; line-height: 1.7; overflow-wrap: anywhere; }.canvas-empty { position: absolute; inset: 0; pointer-events: none; }
@media(max-width: 680px) { .canvas-toolbar { flex-wrap: wrap; padding: 12px 14px; }.service-search { width: 100%; }.canvas-options { width: 100%; justify-content: space-between; gap: 10px; }.canvas-footer { flex-wrap: wrap; gap: 9px; padding: 12px 14px; }.topology-viewport { height: 440px; }.search-summary { max-width: calc(100% - 40px); bottom: 72px; }.canvas-zoom { bottom: 16px; right: 16px; } }
</style>
