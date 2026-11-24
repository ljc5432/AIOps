import { createRouter, createWebHistory } from 'vue-router'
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

// 路由守卫：无 token 时先探测后端是否开启认证（匿名模式 /api/auth/me 返回 200），
// 开启认证则引导到登录页。已登录访问 /login 直接回首页。
router.beforeEach(async (to) => {
  if (to.path === '/login') {
    return getToken() ? { path: '/overview' } : true
  }
  if (getToken()) return true
  try {
    const base = import.meta.env.VITE_API_BASE || ''
    const res = await fetch(`${base}/api/auth/me`)
    if (res.ok) return true // 后端 AUTH_ENABLED=false，匿名放行
  } catch {
    // 后端不可达也先去登录页，登录时会有明确报错
  }
  return { path: '/login', query: { redirect: to.fullPath } }
})

export default router
