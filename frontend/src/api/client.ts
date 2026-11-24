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

export async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: { 'Content-Type': 'application/json', ...authHeaders(), ...(init?.headers || {}) },
  })
  if (res.status === 401 && !path.startsWith('/api/auth/login')) {
    handleUnauthorized()
    throw new Error('登录已失效，请重新登录')
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(data?.error?.message || data?.detail || `请求失败: ${res.status}`)
  }
  return data as T
}
