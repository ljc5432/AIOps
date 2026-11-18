<script setup lang="ts">
import { onMounted, ref } from 'vue'
import {
  createDocument,
  deleteDocument,
  listDocuments,
  searchKnowledge,
  type KnowledgeDocument,
  type KnowledgeSearchHit,
  type KnowledgeSearchOut,
} from '../api/knowledge'
import { shortId } from '../utils/format'

const DOC_TYPES = ['markdown', 'text', 'other'] as const

// ---- 导入表单 ----
const title = ref('')
const source = ref('')
const docType = ref<(typeof DOC_TYPES)[number]>('markdown')
const content = ref('')
const submitting = ref(false)
const submitError = ref('')
const submitSuccess = ref('')

// ---- 文档列表 ----
const docs = ref<KnowledgeDocument[]>([])
const listLoading = ref(false)
const listError = ref('')
// 待确认删除的文档（页面内确认条，避免原生 confirm 阻塞主线程导致页面卡死）
const pendingDelete = ref<KnowledgeDocument | null>(null)
const deleting = ref(false)

// ---- 检索验证 ----
const query = ref('')
const topK = ref(5)
const searching = ref(false)
const searchError = ref('')
const searched = ref(false)
const searchOut = ref<KnowledgeSearchOut | null>(null)

function fmtTime(v: string | null): string {
  if (!v) return '—'
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString()
}

function docTypeBadge(t: string): string {
  if (t === 'markdown') return 'badge-blue'
  if (t === 'text') return 'badge-green'
  return 'badge-gray'
}

async function loadDocs() {
  listLoading.value = true
  listError.value = ''
  try {
    const res = await listDocuments()
    docs.value = res.items
  } catch (e: unknown) {
    listError.value = (e as Error).message
  } finally {
    listLoading.value = false
  }
}

async function onSubmit() {
  submitError.value = ''
  submitSuccess.value = ''
  if (!content.value.trim()) {
    submitError.value = '文档内容不能为空'
    return
  }
  submitting.value = true
  try {
    const created = await createDocument({
      title: title.value.trim() || undefined,
      source: source.value.trim() || undefined,
      doc_type: docType.value,
      content: content.value,
    })
    // 成功：清空表单、刷新列表、提示
    title.value = ''
    source.value = ''
    docType.value = 'markdown'
    content.value = ''
    submitSuccess.value = `导入成功：${created.title}（${created.chunk_count} 个片段）`
    await loadDocs()
  } catch (e: unknown) {
    submitError.value = (e as Error).message
  } finally {
    submitting.value = false
  }
}

function askDelete(doc: KnowledgeDocument) {
  // 只设置待确认状态，弹出页面内确认条（非阻塞）
  pendingDelete.value = doc
}

async function doDelete() {
  const doc = pendingDelete.value
  if (!doc || deleting.value) return
  deleting.value = true
  listError.value = ''
  try {
    await deleteDocument(doc.doc_id)
    // 删除后若当前检索结果命中该文档，也清空检索结果以保持一致
    if (searchOut.value) {
      const remaining = searchOut.value.hits.filter((h) => h.doc_id !== doc.doc_id)
      searchOut.value = { ...searchOut.value, total: remaining.length, hits: remaining }
    }
    await loadDocs()
    pendingDelete.value = null
  } catch (e: unknown) {
    listError.value = (e as Error).message
  } finally {
    deleting.value = false
  }
}

async function onSearch() {
  searchError.value = ''
  searched.value = true
  if (!query.value.trim()) {
    searchError.value = '检索查询不能为空'
    searchOut.value = null
    return
  }
  const k = Number(topK.value)
  if (!Number.isFinite(k) || k < 1) {
    searchError.value = 'top_k 需为不小于 1 的整数'
    searchOut.value = null
    return
  }
  searching.value = true
  try {
    searchOut.value = await searchKnowledge(query.value.trim(), Math.floor(k))
  } catch (e: unknown) {
    searchError.value = (e as Error).message
    searchOut.value = null
  } finally {
    searching.value = false
  }
}

const hits = (): KnowledgeSearchHit[] => searchOut.value?.hits ?? []

onMounted(loadDocs)
</script>

<template>
  <section>
    <h2>知识库管理</h2>
    <p class="muted">导入运维知识文档，构建可检索的向量知识库，并验证语义检索命中效果。</p>

    <!-- ① 导入文档 -->
    <div class="panel">
      <h3>导入文档</h3>
      <div class="row">
        <label>
          标题
          <input v-model="title" placeholder="文档标题（可选）" style="width: 220px" />
        </label>
        <label>
          来源
          <input v-model="source" placeholder="source（可选）" style="width: 220px" />
        </label>
        <label>
          类型
          <select v-model="docType">
            <option v-for="t in DOC_TYPES" :key="t" :value="t">{{ t }}</option>
          </select>
        </label>
      </div>
      <div class="row col-stacked">
        <label class="block-label">内容</label>
        <textarea v-model="content" rows="6" placeholder="粘贴文档正文，支持 Markdown / 纯文本"></textarea>
      </div>
      <div class="row">
        <button @click="onSubmit" :disabled="submitting">
          {{ submitting ? '导入中…' : '导入文档' }}
        </button>
        <span v-if="submitError" class="err">{{ submitError }}</span>
        <span v-else-if="submitSuccess" class="ok">{{ submitSuccess }}</span>
      </div>
    </div>

    <!-- ② 文档列表 -->
    <div class="panel">
      <div class="panel-head">
        <h3>文档列表</h3>
        <button class="btn-link" @click="loadDocs" :disabled="listLoading">刷新</button>
      </div>
      <div v-if="pendingDelete" class="confirm-bar">
        <div class="confirm-text">删除文档「{{ pendingDelete.title }}」？此操作不可恢复。</div>
        <div class="confirm-actions">
          <button class="btn-danger" :disabled="deleting" @click="doDelete">
            {{ deleting ? '删除中…' : '确定删除' }}
          </button>
          <button class="btn-link" :disabled="deleting" @click="pendingDelete = null">取消</button>
        </div>
      </div>
      <p v-if="listLoading" class="muted">加载中…</p>
      <p v-else-if="listError" class="err">{{ listError }}</p>
      <table v-else class="tbl">
        <thead>
          <tr>
            <th>标题</th>
            <th>来源</th>
            <th>类型</th>
            <th>片段数</th>
            <th>创建时间</th>
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="d in docs" :key="d.doc_id" :class="{ pending: pendingDelete?.doc_id === d.doc_id }">
            <td>
              <strong>{{ d.title }}</strong>
              <div class="mono muted" :title="d.doc_id">{{ shortId(d.doc_id) }}</div>
            </td>
            <td>{{ d.source || '—' }}</td>
            <td><span :class="['badge', docTypeBadge(d.doc_type)]">{{ d.doc_type }}</span></td>
            <td>{{ d.chunk_count }}</td>
            <td>{{ fmtTime(d.created_at) }}</td>
            <td>
              <button class="btn-danger" @click="askDelete(d)">删除</button>
            </td>
          </tr>
          <tr v-if="!docs.length">
            <td colspan="6" class="muted">暂无文档，先在上方导入一篇。</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- ③ 检索验证 -->
    <div class="panel">
      <h3>检索验证</h3>
      <div class="row">
        <label>
          查询
          <input v-model="query" placeholder="输入检索语句，如：支付超时如何排查" style="width: 320px" />
        </label>
        <label>
          top_k
          <input v-model.number="topK" type="number" min="1" max="50" style="width: 80px" />
        </label>
        <button @click="onSearch" :disabled="searching">
          {{ searching ? '检索中…' : '检索' }}
        </button>
      </div>

      <p v-if="searchError" class="err">{{ searchError }}</p>
      <template v-else-if="searched">
        <p v-if="searching" class="muted">检索中…</p>
        <p v-else-if="hits().length" class="muted">
          命中 {{ searchOut?.total }} 条片段（query: {{ searchOut?.query }}）
        </p>
        <table v-if="hits().length" class="tbl">
          <colgroup><col style="width: 52%" /><col style="width: 12%" /><col style="width: 26%" /><col style="width: 10%" /></colgroup>
          <thead>
            <tr><th>片段文本</th><th>分数</th><th>来源</th><th>chunk</th></tr>
          </thead>
          <tbody>
            <tr v-for="(h, i) in hits()" :key="i">
              <td class="hit-text">{{ h.text }}</td>
              <td class="mono">{{ h.score.toFixed(4) }}</td>
              <td>{{ h.source || shortId(h.doc_id) }}<div class="mono muted" :title="h.doc_id">{{ shortId(h.doc_id) }}</div></td>
              <td>{{ h.chunk_index ?? '—' }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else-if="!searching" class="muted">未命中任何片段。</p>
      </template>
      <p v-else class="muted">输入查询并点击「检索」验证知识库命中效果。</p>
    </div>
  </section>
</template>

<style scoped>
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
.col-stacked {
  flex-direction: column;
  align-items: stretch;
}
.block-label {
  margin-right: 0;
}
textarea {
  width: 100%;
  padding: 8px 10px;
  border: 1px solid #d1d5db;
  border-radius: 6px;
  background: #fff;
  font-size: 14px;
  color: #1f2933;
  font-family: inherit;
  resize: vertical;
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
.btn-danger {
  background: #b91c1c;
  padding: 5px 12px;
  font-size: 13px;
}
.btn-danger:hover:not(:disabled) {
  background: #991b1b;
}
.btn-danger:disabled {
  opacity: 0.6;
  cursor: default;
}
.confirm-bar {
  border: 1px solid #fecaca;
  background: #fef2f2;
  border-radius: 6px;
  padding: 10px 12px;
  margin-bottom: 12px;
}
.confirm-text {
  font-size: 13px;
  color: #991b1b;
  line-height: 1.5;
  margin-bottom: 8px;
  word-break: break-all;
}
.confirm-actions {
  display: flex;
  gap: 8px;
  align-items: center;
}
tr.pending td {
  background: #fef2f2;
}
.ok {
  color: #166534;
  font-size: 13px;
}
.tbl {
  table-layout: fixed;
}
.tbl th,
.tbl td {
  word-break: break-word;
  overflow-wrap: anywhere;
  vertical-align: top;
}
.hit-text {
  white-space: pre-wrap;
  line-height: 1.6;
}
</style>
