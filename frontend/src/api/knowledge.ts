import { http } from './client'

export interface KnowledgeDocument {
  doc_id: string
  title: string
  source: string | null
  doc_type: string
  chunk_count: number
  content_hash: string | null
  attributes: Record<string, unknown> | null
  created_at: string
}

export interface KnowledgeDocumentList {
  total: number
  items: KnowledgeDocument[]
}

export interface KnowledgeSearchHit {
  text: string
  score: number
  doc_id: string
  source: string | null
  chunk_index: number | null
}

export interface KnowledgeSearchOut {
  query: string
  total: number
  hits: KnowledgeSearchHit[]
}

export function createDocument(body: {
  title?: string
  content: string
  source?: string
  doc_type?: string
}): Promise<KnowledgeDocument> {
  return http<KnowledgeDocument>('/api/knowledge/documents', {
    method: 'POST',
    body: JSON.stringify(body),
  })
}

export function listDocuments(limit = 50, offset = 0): Promise<KnowledgeDocumentList> {
  return http<KnowledgeDocumentList>(`/api/knowledge/documents?limit=${limit}&offset=${offset}`)
}

export function searchKnowledge(q: string, topK = 5): Promise<KnowledgeSearchOut> {
  const qs = new URLSearchParams({ q, top_k: String(topK) })
  return http<KnowledgeSearchOut>(`/api/knowledge/search?${qs.toString()}`)
}

export function deleteDocument(docId: string): Promise<{ doc_id: string; deleted: boolean }> {
  return http<{ doc_id: string; deleted: boolean }>(`/api/knowledge/documents/${docId}`, {
    method: 'DELETE',
  })
}
