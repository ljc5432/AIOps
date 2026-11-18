<script setup lang="ts">
import { onUnmounted, ref } from 'vue'
import { getTask, type TaskRun } from '../api/tasks'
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

let timer: number | null = null

function stopPolling() {
  if (timer !== null) {
    clearInterval(timer)
    timer = null
  }
}

onUnmounted(stopPolling)

function pollTask(taskId: string, onDone?: () => void) {
  stopPolling()
  timer = window.setInterval(async () => {
    const t: TaskRun = await getTask(taskId)
    if (TERMINAL.has(t.status)) {
      stopPolling()
      await refresh()
      onDone?.()
    }
  }, 1000)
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
  error.value = ''
  try {
    const created = await createDataset({ dataset_name: 'core_scenario', preset_scenario: 'core_scenario' })
    selected.value = created.dataset
    pollTask(created.task.task_id)
  } catch (e: unknown) {
    error.value = (e as Error).message
  }
}

async function onUpload() {
  error.value = ''
  const f = fileInput.value?.files?.[0]
  if (!f) {
    error.value = '请先选择文件'
    return
  }
  try {
    const created = await uploadDataset(f, uploadName.value || 'upload')
    selected.value = created.dataset
    pollTask(created.task.task_id)
  } catch (e: unknown) {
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
  metrics.value = await getMetrics(selected.value.dataset_version_id, {
    entity_id: filterEntity.value || undefined,
  })
}

async function onBuildGraph() {
  if (!selected.value) return
  error.value = ''
  graph.value = null
  try {
    const created = await buildGraph(selected.value.dataset_version_id)
    pollTask(created.task.task_id, async () => {
      graph.value = await getGraph(selected.value!.dataset_version_id)
    })
  } catch (e: unknown) {
    error.value = (e as Error).message
  }
}

refresh()
</script>

<template>
  <section>
    <h2>数据导入与查询</h2>
    <p v-if="error" class="err">{{ error }}</p>

    <div class="panel">
      <h3>导入数据集</h3>
      <div class="row">
        <button @click="importPreset" :disabled="!!timer">导入 core_scenario 预置数据集</button>
      </div>
      <div class="row">
        <input v-model="uploadName" placeholder="数据集名称" />
        <input ref="fileInput" type="file" accept=".csv,.json,.jsonl,.parquet" />
        <button @click="onUpload" :disabled="!!timer">上传并导入</button>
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
        <button @click="onBuildGraph" :disabled="!!timer">构建图快照</button>
        <p v-if="graph">节点 {{ graph.node_count }} / 边 {{ graph.edge_count }}</p>
      </div>
    </div>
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
