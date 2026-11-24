import { authHeaders, http } from './client'

const BASE = import.meta.env.VITE_API_BASE || ''

export interface ChatReference {
  text: string
  score: number
  doc_id: string
  source: string | null
  chunk_index: number | null
}

export interface Conversation {
  conversation_id: string
  title: string
  created_at: string
  updated_at: string
}

export interface ConversationList {
  total: number
  items: Conversation[]
}

export interface ConversationMessage {
  id: number
  conversation_id: string
  role: 'user' | 'assistant'
  content: string
  references: ChatReference[] | null
  feedback?: 'up' | 'down' | null
  created_at: string
}

export interface ConversationMessageList {
  total: number
  items: ConversationMessage[]
}

export function createConversation(): Promise<Conversation> {
  return http<Conversation>('/api/chat/conversations', { method: 'POST' })
}

export function listConversations(): Promise<ConversationList> {
  return http<ConversationList>('/api/chat/conversations')
}

export function listMessages(conversationId: string): Promise<ConversationMessageList> {
  return http<ConversationMessageList>(`/api/chat/conversations/${conversationId}/messages`)
}

export function deleteConversation(conversationId: string): Promise<{ conversation_id: string; deleted: boolean }> {
  return http<{ conversation_id: string; deleted: boolean }>(
    `/api/chat/conversations/${conversationId}`,
    { method: 'DELETE' },
  )
}

export function sendFeedback(
  messageId: number,
  rating: 'up' | 'down',
): Promise<{ message_id: number; rating: string }> {
  return http(`/api/chat/messages/${messageId}/feedback`, {
    method: 'POST',
    body: JSON.stringify({ rating }),
  })
}

export interface StreamCallbacks {
  onDelta: (text: string) => void
  onDone: (references: ChatReference[]) => void
}

/** 发送消息并以 SSE 流式接收：逐块回调 onDelta，结束回调 onDone(引用)。
 *  传入 signal 可在切换/删除/卸载时主动中止流式请求。 */
export async function streamMessage(
  conversationId: string,
  content: string,
  callbacks: StreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${BASE}/api/chat/conversations/${conversationId}/messages`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ content }),
    signal,
  })
  if (!res.ok || !res.body) {
    const data = await res.json().catch(() => ({}))
    throw new Error(data?.error?.message || `请求失败: ${res.status}`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let fullyRead = false

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) {
        fullyRead = true
        break
      }
      buffer += decoder.decode(value, { stream: true })

      // 每个 SSE 事件以空行结尾
      let sep: number
      while ((sep = buffer.indexOf('\n\n')) !== -1) {
        const rawEvent = buffer.slice(0, sep)
        buffer = buffer.slice(sep + 2)
        let eventType = ''
        let dataStr = ''
        for (const line of rawEvent.split('\n')) {
          if (line.startsWith('event: ')) eventType = line.slice(7).trim()
          else if (line.startsWith('data: ')) dataStr = line.slice(6)
        }
        if (!dataStr) continue
        let payload: Record<string, unknown> = {}
        try {
          payload = JSON.parse(dataStr) as Record<string, unknown>
        } catch {
          continue
        }
        if (eventType === 'delta') {
          const text = typeof payload.text === 'string' ? payload.text : ''
          if (text) callbacks.onDelta(text)
        } else if (eventType === 'done') {
          const refs = Array.isArray(payload.references) ? (payload.references as ChatReference[]) : []
          callbacks.onDone(refs)
        }
      }
    }
  } finally {
    if (fullyRead) {
      // 正常读完：响应体已自然结束，仅释放 reader 锁即可。
      // 注意：对已读完的 fetch body 调用 cancel()，Chrome 会把该请求记为中止，
      // 延迟到后续发起新请求（如删除会话）时刷到控制台，表现为 net::ERR_ABORTED。
      // 故正常完成路径绝不 cancel。
      try {
        reader.releaseLock()
      } catch {
        /* 锁已自动释放则忽略 */
      }
    } else {
      // 异常或被 signal 中止：cancel 以释放底层连接
      reader.cancel().catch(() => {})
    }
  }
}
