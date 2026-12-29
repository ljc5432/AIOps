// 开发环境走 Vite 代理（/api、/health → 后端 8000），无需 CORS。
const BASE = import.meta.env.VITE_API_BASE || ''

const TOKEN_KEY = 'aiops_token'

export function getToken(): string {
  return localStorage.getItem(TOKEN_KEY) || ''
}

export function setToken(token: string) {
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY)
}

/** 认证头：无 token 时返回空对象（登录/健康检查不需要）。 */
export function authHeaders(): Record<string, string> {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

function handleUnauthorized() {
  clearToken()
  // 避免在登录页重复跳转
  if (!location.pathname.startsWith('/login')) {
    location.href = '/login'
  }
}

export class HttpError extends Error {
  constructor(message: string, public status: number, public retryAfterMs = 0) { super(message) }
}

// Uncertain submissions keep their key until a definitive response, including a manual retry.
const pendingKeys = new Map<string, string>()
const sleep = (ms: number) => new Promise((resolve) => window.setTimeout(resolve, ms))

function requestKey(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID()
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, '0')).join('')
}

function submissionFingerprint(path: string, body: BodyInit | null | undefined): string {
  if (body instanceof FormData) {
    const fields: string[] = []
    body.forEach((value, key) => fields.push(`${key}:${value instanceof File
      ? `${value.name}:${value.size}:${value.lastModified}` : value}`))
    return `${path}|${fields.join('|')}`
  }
  return `${path}|${String(body || '')}`
}

export async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const method = (init?.method || 'GET').toUpperCase()
  const submitting = method === 'POST' && /^\/api\/(tasks$|datasets($|\/upload$|\/[^/]+\/graph$)|(detection|correlation|diagnosis)\/runs$)/.test(path)
  const fingerprint = submissionFingerprint(path, init?.body)
  const headers = new Headers({ ...authHeaders() })
  new Headers(init?.headers).forEach((value, key) => headers.set(key, value))
  if (!(init?.body instanceof FormData)) headers.set('Content-Type', 'application/json')
  if (submitting && !headers.has('Idempotency-Key')) {
    if (!pendingKeys.has(fingerprint)) pendingKeys.set(fingerprint, requestKey())
    headers.set('Idempotency-Key', pendingKeys.get(fingerprint)!)
  }
  const retryable = method === 'GET' || submitting
  for (let attempt = 0; ; attempt++) {
    const controller = new AbortController()
    let timedOut = false
    const cancel = () => controller.abort(init?.signal?.reason)
    init?.signal?.addEventListener('abort', cancel, { once: true })
    if (init?.signal?.aborted) cancel()
    const deadline = window.setTimeout(() => { timedOut = true; controller.abort() },
      init?.body instanceof FormData ? 120000 : 30000)
    try {
      const res = await fetch(`${BASE}${path}`, { ...init, headers, signal: controller.signal })
      if (res.status === 401 && !path.startsWith('/api/auth/login')) {
        handleUnauthorized()
        throw new HttpError('登录已失效，请重新登录', 401)
      }
      const data = await res.json().catch(() => {
        if (res.ok) throw new TypeError('响应内容不完整，请重试查询或提交')
        return {}
      })
      if (!res.ok) {
        const raw = res.headers.get('Retry-After') || ''
        const seconds = Number(raw)
        const retryAfterMs = raw ? (Number.isFinite(seconds) ? seconds * 1000 : Date.parse(raw) - Date.now()) : 0
        throw new HttpError(data?.error?.message || data?.detail || `请求失败: ${res.status}`,
          res.status, Math.max(0, Math.min(30000, retryAfterMs || 0)))
      }
      if (submitting) pendingKeys.delete(fingerprint)
      return data as T
    } catch (caught) {
      const error = timedOut ? new TypeError('请求超时，请重试查询或提交') : caught
      const transient = error instanceof TypeError || error instanceof HttpError &&
        (error.status === 429 || error.status >= 500)
      if (submitting && error instanceof HttpError && error.status < 500 && error.status !== 429) {
        pendingKeys.delete(fingerprint)
      }
      if (!retryable || !transient || attempt >= 2 || init?.signal?.aborted) throw error
      const wait = error instanceof HttpError ? error.retryAfterMs : 0
      await sleep(Math.max(wait, 600 * 2 ** attempt) + Math.random() * 250)
    } finally {
      window.clearTimeout(deadline)
      init?.signal?.removeEventListener('abort', cancel)
    }
  }
}
