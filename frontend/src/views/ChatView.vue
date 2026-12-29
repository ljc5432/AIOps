<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, reactive, ref } from 'vue'
import {
  createConversation,
  deleteConversation,
  listConversations,
  listMessages,
  sendFeedback,
  streamMessage,
  type ChatReference,
  type Conversation,
  type ConversationMessage,
} from '../api/chat'
import MarkdownText from '../components/MarkdownText.vue'
import { shortId } from '../utils/format'

interface ChatMsg extends ConversationMessage {
  streaming?: boolean
  stopped?: boolean
}

const conversations = ref<Conversation[]>([])
const activeId = ref<string | null>(null)
const messages = ref<ChatMsg[]>([])
const input = ref('')
const sending = ref(false)
const error = ref('')
const listLoading = ref(false)
const msgBox = ref<HTMLElement | null>(null)
// 待确认删除的会话（页面内确认条，避免原生 confirm 阻塞主线程导致页面卡死）
const pendingDelete = ref<Conversation | null>(null)
const deleting = ref(false)
// 正在提交反馈的消息 id，避免重复点击
const ratingSaving = ref<number | null>(null)
let tempId = -1
// 流式请求控制器：切换/删除/卸载时主动中止，避免 lingering 连接报错
let streamController: AbortController | null = null
// 防过期请求回写：每次加载递增 token，回写前校验仍是最新一次
let listLoadToken = 0
let msgLoadToken = 0

function abortStream() {
  if (streamController) {
    streamController.abort()
    streamController = null
  }
}

function fmtTime(v: string | null): string {
  if (!v) return '—'
  const d = new Date(v)
  return Number.isNaN(d.getTime()) ? v : d.toLocaleString()
}

function scrollToBottom() {
  nextTick(() => {
    if (msgBox.value) msgBox.value.scrollTop = msgBox.value.scrollHeight
  })
}

async function loadConversations() {
  const token = ++listLoadToken
  listLoading.value = true
  error.value = ''
  try {
    const res = await listConversations()
    if (token !== listLoadToken) return // 已被更新的请求取代，丢弃过期结果
    conversations.value = res.items
  } catch (e: unknown) {
    if (token !== listLoadToken) return
    error.value = (e as Error).message
  } finally {
    if (token === listLoadToken) listLoading.value = false
  }
}

async function loadMessages() {
  const id = activeId.value
  const token = ++msgLoadToken
  if (!id) {
    messages.value = []
    return
  }
  try {
    const res = await listMessages(id)
    // 会话已切换或被更新的加载取代，丢弃过期结果（避免回写 404 报错覆盖当前视图）
    if (token !== msgLoadToken || activeId.value !== id) return
    messages.value = res.items
    scrollToBottom()
  } catch (e: unknown) {
    if (token !== msgLoadToken || activeId.value !== id) return
    error.value = (e as Error).message
  }
}

async function selectConversation(id: string) {
  if (sending.value || id === activeId.value) return
  pendingDelete.value = null // 切换会话时收起待确认删除条，避免误删
  activeId.value = id
  messages.value = []
  error.value = ''
  await loadMessages()
}

async function newConversation() {
  if (sending.value) return
  pendingDelete.value = null
  error.value = ''
  try {
    const conv = await createConversation()
    conversations.value.unshift(conv)
    activeId.value = conv.conversation_id
    messages.value = []
  } catch (e: unknown) {
    error.value = (e as Error).message
  }
}

function askDelete(conv: Conversation, evt: Event) {
  evt.stopPropagation()
  if (sending.value) return
  // 只设置待确认状态，弹出页面内确认条（非阻塞）
  pendingDelete.value = conv
}

async function doDelete() {
  const conv = pendingDelete.value
  if (!conv || deleting.value) return
  deleting.value = true
  // 删除前中止该会话可能残留的流式连接，避免被后续请求中止而报错
  if (activeId.value === conv.conversation_id) abortStream()
  error.value = ''
  try {
    await deleteConversation(conv.conversation_id)
    conversations.value = conversations.value.filter((c) => c.conversation_id !== conv.conversation_id)
    if (activeId.value === conv.conversation_id) {
      activeId.value = conversations.value[0]?.conversation_id ?? null
      await loadMessages()
    }
    pendingDelete.value = null
  } catch (e: unknown) {
    error.value = (e as Error).message
  } finally {
    deleting.value = false
  }
}

async function send() {
  const text = input.value.trim()
  if (!text || sending.value || !activeId.value) return
  ++msgLoadToken // 上一轮历史记录回读不能覆盖即将接收的分片
  sending.value = true
  error.value = ''

  const cid = activeId.value
  const userMsg: ChatMsg = {
    id: tempId--,
    conversation_id: cid,
    role: 'user',
    content: text,
    references: null,
    created_at: new Date().toISOString(),
  }
  // 回调和模板共用同一响应式对象，让每个分片和结束标记都能触发更新。
  const assistantMsg = reactive<ChatMsg>({
    id: tempId--,
    conversation_id: cid,
    role: 'assistant',
    content: '',
    references: null,
    created_at: new Date().toISOString(),
    streaming: true,
  })
  messages.value.push(userMsg, assistantMsg)
  input.value = ''
  scrollToBottom()

  abortStream()
  const controller = new AbortController()
  streamController = controller
  let aborted = false
  try {
    await streamMessage(
      cid,
      text,
      {
        onDelta: (chunk) => {
          if (controller.signal.aborted || activeId.value !== cid) return
          assistantMsg.content += chunk
          scrollToBottom()
        },
        onDone: (refs: ChatReference[]) => {
          if (controller.signal.aborted || activeId.value !== cid) return
          assistantMsg.references = refs
          assistantMsg.streaming = false
        },
      },
      controller.signal,
    )
  } catch (e: unknown) {
    if (controller.signal.aborted || (e as Error).name === 'AbortError') {
      // 切换/删除/卸载导致的主动中止，不视为错误
      aborted = true
    } else {
      assistantMsg.content = `请求出错：${(e as Error).message}`
      assistantMsg.streaming = false
      error.value = (e as Error).message
    }
  } finally {
    streamController = null
    sending.value = false
    // 主动中止时不回读（会话可能已切换/删除），避免过期请求覆盖当前视图
    if (!aborted && !controller.signal.aborted && activeId.value === cid) {
      await loadMessages()
      scrollToBottom()
    }
  }
}

function stopGeneration() {
  if (!sending.value) return
  const last = messages.value[messages.value.length - 1]
  if (last?.role === 'assistant') {
    last.streaming = false
    last.stopped = true
  }
  abortStream() // 即使流在中止后正常结束，也保留已收到的内容
}

async function rate(m: ChatMsg, rating: 'up' | 'down') {
  if (ratingSaving.value !== null || m.id < 0) return
  const prev = m.feedback ?? null
  m.feedback = rating
  ratingSaving.value = m.id
  error.value = ''
  try {
    await sendFeedback(m.id, rating)
  } catch (e: unknown) {
    m.feedback = prev
    error.value = (e as Error).message
  } finally {
    ratingSaving.value = null
  }
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault()
    send()
  }
}

onMounted(async () => {
  await loadConversations()
  if (conversations.value.length) {
    activeId.value = conversations.value[0].conversation_id
    await loadMessages()
  }
})

onUnmounted(() => {
  abortStream()
})
</script>

<template>
  <section>
    <h2>智能对话</h2>
    <p class="muted">基于知识库的自然语言问答，回答仅来源于已入库知识片段，可追溯引用来源。</p>

    <p v-if="error" class="err">{{ error }}</p>

    <div class="chat-layout">
      <!-- 侧栏：会话列表 -->
      <aside class="panel sidebar">
        <div class="sidebar-head">
          <h3>会话</h3>
          <button class="btn-link" @click="newConversation" :disabled="sending">+ 新建</button>
        </div>
        <div v-if="pendingDelete" class="confirm-bar">
          <div class="confirm-text">删除会话「{{ pendingDelete.title }}」？历史消息将一并清除。</div>
          <div class="confirm-actions">
            <button class="btn-danger" :disabled="deleting" @click="doDelete">
              {{ deleting ? '删除中…' : '确定删除' }}
            </button>
            <button class="btn-link" :disabled="deleting" @click="pendingDelete = null">取消</button>
          </div>
        </div>
        <p v-if="listLoading" class="muted">加载中…</p>
        <ul v-else class="conv-list">
          <li
            v-for="c in conversations"
            :key="c.conversation_id"
            :class="['conv-item', { active: c.conversation_id === activeId, pending: c.conversation_id === pendingDelete?.conversation_id }]"
            @click="selectConversation(c.conversation_id)"
          >
            <div class="conv-main">
              <div class="conv-title">{{ c.title }}</div>
              <div class="mono muted" :title="c.conversation_id">{{ shortId(c.conversation_id) }}</div>
            </div>
            <button class="btn-del" title="删除会话" @click="askDelete(c, $event)">×</button>
          </li>
          <li v-if="!conversations.length" class="muted empty">暂无会话，点击「+ 新建」开始。</li>
        </ul>
      </aside>

      <!-- 主区：消息 + 输入 -->
      <div class="panel chat-main">
        <template v-if="activeId">
          <div ref="msgBox" class="msg-box">
            <div v-if="!messages.length" class="muted empty-center">
              输入问题开始对话。回答仅基于知识库内容，无相关命中时会明确告知。
            </div>
            <div
              v-for="m in messages"
              :key="m.id"
              :class="['msg-row', m.role]"
            >
              <div class="bubble">
                <div class="msg-meta">
                  <span :class="['badge', m.role === 'user' ? 'badge-blue' : 'badge-green']">
                    {{ m.role === 'user' ? '我' : '助手' }}
                  </span>
                  <span class="muted">{{ fmtTime(m.created_at) }}</span>
                </div>
                <MarkdownText v-if="m.role === 'assistant'" :text="m.content" />
                <div v-else class="msg-content">{{ m.content }}</div>
                <span v-if="m.streaming" class="cursor">▋</span>
                <div v-if="m.stopped && !m.streaming" class="stopped-hint">已停止生成</div>
                <div v-if="m.role === 'assistant' && !m.streaming && m.id > 0" class="fb-row">
                  <button
                    :class="['fb-btn', { on: m.feedback === 'up' }]"
                    :disabled="ratingSaving === m.id"
                    @click="rate(m, 'up')"
                  >
                    有用
                  </button>
                  <button
                    :class="['fb-btn', { on: m.feedback === 'down' }]"
                    :disabled="ratingSaving === m.id"
                    @click="rate(m, 'down')"
                  >
                    没用
                  </button>
                </div>
                <div v-if="m.references && m.references.length" class="refs">
                  <details>
                    <summary>引用来源（{{ m.references.length }}）</summary>
                    <div v-for="(r, i) in m.references" :key="i" class="ref-item">
                      <div class="ref-head">
                        <span class="mono">{{ r.source || shortId(r.doc_id) }}</span>
                        <span class="mono muted">score {{ r.score.toFixed(4) }}</span>
                      </div>
                      <div class="ref-text">{{ r.text }}</div>
                    </div>
                  </details>
                </div>
              </div>
            </div>
          </div>
          <div class="input-row">
            <textarea
              v-model="input"
              rows="2"
              placeholder="输入问题，Enter 发送 / Shift+Enter 换行"
              :disabled="sending"
              @keydown="onKeydown"
            ></textarea>
            <button v-if="sending" class="btn-stop" @click="stopGeneration">停止</button>
            <button v-else @click="send" :disabled="!input.trim()">发送</button>
          </div>
        </template>
        <div v-else class="empty-center">
          <p class="muted">还没有会话。</p>
          <button @click="newConversation">新建对话</button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.chat-layout {
  display: flex;
  gap: 16px;
  margin-top: 12px;
  align-items: stretch;
}
.sidebar {
  width: 260px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
}
.sidebar-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 8px;
}
.sidebar-head h3 {
  margin: 0;
}
.conv-list {
  list-style: none;
  margin: 0;
  padding: 0;
  overflow-y: auto;
}
.conv-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 8px;
  border-radius: 6px;
  cursor: pointer;
  border: 1px solid transparent;
}
.conv-item:hover {
  background: #f9fafb;
}
.conv-item.active {
  background: #eff6ff;
  border-color: #bfdbfe;
}
.conv-main {
  flex: 1;
  min-width: 0;
}
.conv-title {
  font-size: 14px;
  font-weight: 600;
  color: #111827;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.btn-del {
  background: transparent;
  color: #9ca3af;
  padding: 0 6px;
  font-size: 18px;
  line-height: 1;
}
.btn-del:hover {
  background: #fee2e2;
  color: #b91c1c;
}
.conv-item.pending {
  background: #fef2f2;
  border-color: #fecaca;
}
.confirm-bar {
  border: 1px solid #fecaca;
  background: #fef2f2;
  border-radius: 6px;
  padding: 8px;
  margin-bottom: 8px;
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
.btn-danger {
  background: #dc2626;
  border: 1px solid #dc2626;
  color: #fff;
  border-radius: 6px;
  padding: 3px 10px;
  font-size: 13px;
  cursor: pointer;
}
.btn-danger:hover:not(:disabled) {
  background: #b91c1c;
  border-color: #b91c1c;
}
.btn-danger:disabled {
  opacity: 0.6;
  cursor: default;
}
.btn-link {
  border: 1px solid #d1d5db;
  background: #fff;
  border-radius: 6px;
  padding: 3px 10px;
  font-size: 13px;
  cursor: pointer;
  color: #374151;
}
.btn-link:hover:not(:disabled) {
  border-color: #2563eb;
  color: #2563eb;
}
.btn-link:disabled {
  opacity: 0.5;
  cursor: default;
}
.chat-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 640px;
}
.msg-box {
  flex: 1;
  overflow-y: auto;
  padding-right: 4px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.msg-row {
  display: flex;
}
.msg-row.user {
  justify-content: flex-end;
}
.msg-row.assistant {
  justify-content: flex-start;
}
.bubble {
  min-width: 0;
  max-width: 78%;
  overflow-wrap: anywhere;
  padding: 10px 14px;
  border-radius: 10px;
  /* 背景与描边由 style.css 的深色主题统一控制，这里只保留布局与文字色 */
  color: var(--text-1, #e6edf7);
}
.msg-row.user .bubble {
  background: #2563eb;
  border-color: #2563eb;
  color: #fff;
}
.msg-row.user .msg-meta .muted {
  color: #bfdbfe;
}
.msg-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  font-size: 12px;
}
.msg-content {
  white-space: pre-wrap;
  line-height: 1.7;
  font-size: 14px;
  word-break: break-word;
}
.cursor {
  display: inline-block;
  margin-left: 1px;
  color: #2563eb;
  animation: blink 1s steps(2, start) infinite;
}
.stopped-hint {
  margin-top: 6px;
  font-size: 12px;
  color: #9ca3af;
}
.fb-row {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}
.fb-btn {
  background: transparent;
  border: 1px solid rgba(148, 163, 184, 0.3);
  color: var(--text-2, #a8b3c7);
  border-radius: 999px;
  padding: 2px 10px;
  font-size: 12px;
  cursor: pointer;
}
.fb-btn:hover:not(:disabled) {
  border-color: rgba(34, 211, 238, 0.6);
  color: var(--accent-cyan, #22d3ee);
}
.fb-btn.on {
  border-color: rgba(34, 211, 238, 0.6);
  background: rgba(34, 211, 238, 0.12);
  color: var(--accent-cyan, #22d3ee);
}
.fb-btn:disabled {
  opacity: 0.6;
  cursor: default;
}
.btn-stop {
  background: rgba(244, 63, 94, 0.1);
  border: 1px solid rgba(244, 63, 94, 0.4);
  color: #fda4af;
  border-radius: 6px;
  padding: 8px 16px;
  font-size: 14px;
  cursor: pointer;
}
.btn-stop:hover {
  background: rgba(244, 63, 94, 0.18);
}
.msg-row.user .cursor {
  color: #fff;
}
@keyframes blink {
  to {
    visibility: hidden;
  }
}
.refs {
  margin-top: 10px;
  border-top: 1px dashed #e5e7eb;
  padding-top: 8px;
}
.refs summary {
  cursor: pointer;
  font-size: 13px;
  color: #2563eb;
}
.ref-item {
  margin-top: 8px;
  padding: 8px 10px;
  background: #f9fafb;
  border-radius: 6px;
  border: 1px solid #e5e7eb;
}
.ref-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  font-size: 12px;
  margin-bottom: 4px;
}
.ref-text {
  font-size: 13px;
  color: #374151;
  white-space: pre-wrap;
  line-height: 1.6;
}
.input-row {
  display: flex;
  gap: 8px;
  margin-top: 12px;
  align-items: flex-end;
}
.input-row textarea {
  flex: 1;
  min-width: 0;
  padding: 8px 10px;
  border: 1px solid #d1d5db;
  border-radius: 6px;
  background: #fff;
  font-size: 14px;
  color: #1f2933;
  font-family: inherit;
  resize: none;
}
.empty,
.empty-center {
  color: #9ca3af;
  font-size: 13px;
}
.empty-center {
  text-align: center;
  margin: auto 0;
}
@media (max-width: 760px) {
  .chat-layout {
    flex-direction: column;
    gap: 12px;
  }
  .sidebar {
    width: 100%;
    margin-top: 0;
    padding: 12px 16px;
  }
  .conv-list { max-height: 118px; }
  .chat-main {
    flex: none;
    height: clamp(420px, 60vh, 640px);
    margin-top: 0;
    padding: 14px;
  }
  .bubble { max-width: 96%; }
}
</style>
