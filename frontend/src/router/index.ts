import { shallowRef } from 'vue'
import { createRouter, createWebHistory, type RouteLocationNormalized } from 'vue-router'
import { getToken } from '../api/client'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: () => import('../views/LoginView.vue') },
    { path: '/overview', name: 'overview', component: () => import('../views/OverviewView.vue') },
    { path: '/', name: 'health', component: () => import('../views/HealthView.vue') },
    { path: '/tasks', name: 'tasks', component: () => import('../views/TasksView.vue') },
    { path: '/data', name: 'data', component: () => import('../views/DataView.vue') },
    { path: '/processing', name: 'processing', component: () => import('../views/ProcessingView.vue') },
    { path: '/detection', name: 'detection', component: () => import('../views/DetectionView.vue') },
    { path: '/analysis', name: 'analysis', component: () => import('../views/AnalysisView.vue') },
    { path: '/correlation', name: 'correlation', component: () => import('../views/CorrelationView.vue') },
    { path: '/topology', name: 'topology', component: () => import('../views/TopologyView.vue') },
    { path: '/knowledge', name: 'knowledge', component: () => import('../views/KnowledgeView.vue') },
    { path: '/diagnosis', name: 'diagnosis', component: () => import('../views/DiagnosisView.vue') },
    { path: '/chat', name: 'chat', component: () => import('../views/ChatView.vue') },
  ],
})

export const navigationIssue = shallowRef<{ message: string; href: string } | null>(null)

function reportIssue(to: RouteLocationNormalized, message: string) {
  const href = to.name ? router.resolve({ name: to.name, query: to.query, hash: to.hash }).href : '/overview'
  navigationIssue.value = { message, href }
  return false
}

// 匿名演示没有登录账号。只有身份接口明确要求认证时才显示登录页。
let attempt = 0
router.beforeEach(async (to) => {
  const current = ++attempt
  const onLogin = to.name === 'login'
  const allow = onLogin ? { path: '/overview', replace: true } : true
  if (getToken()) return allow
  const controller = new AbortController()
  const timeout = window.setTimeout(() => controller.abort(), 8000)
  try {
    const base = import.meta.env.VITE_API_BASE || ''
    const res = await fetch(`${base}/api/auth/me`, { signal: controller.signal, cache: 'no-store' })
    if (current !== attempt) return false
    if (res.status === 401) {
      return onLogin ? true : { path: '/login', query: { redirect: to.fullPath } }
    }
    if (!res.ok) return reportIssue(to, `身份接口返回 HTTP ${res.status}。`)
    const identity = await res.json().catch(() => null)
    if (current !== attempt) return false
    if (typeof identity?.username !== 'string') return reportIssue(to, '身份接口返回的内容无效，请检查后端地址。')
    return allow
  } catch {
    if (current !== attempt) return false
    return reportIssue(to, controller.signal.aborted ? '等待后端响应超时。' : '无法连接到后端服务。')
  } finally {
    window.clearTimeout(timeout)
  }
})

router.afterEach((_to, _from, failure) => {
  if (!failure) navigationIssue.value = null
})
router.onError((_error, to) => {
  reportIssue(to, '页面资源加载失败。如果刚更新过前端，请重新加载页面。')
})

export default router
