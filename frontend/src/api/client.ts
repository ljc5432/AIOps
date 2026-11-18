// 开发环境走 Vite 代理（/api、/health → 后端 8000），无需 CORS。
const BASE = import.meta.env.VITE_API_BASE || ''

export async function http<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    throw new Error(data?.error?.message || `请求失败: ${res.status}`)
  }
  return data as T
}
