<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { clearToken } from './api/client'
import { navigationIssue } from './router'

const route = useRoute()
const router = useRouter()
const isWide = computed(() => route.name === 'overview' || route.name === 'topology')
const isTopology = computed(() => route.name === 'topology')
const isLogin = computed(() => route.name === 'login')
const username = ref(localStorage.getItem('aiops_username') || '')

router.afterEach(() => {
  username.value = localStorage.getItem('aiops_username') || ''
})

function logout() {
  clearToken()
  localStorage.removeItem('aiops_username')
  router.push('/login')
}
</script>

<template>
  <div class="app" :class="{ 'topology-mode': isTopology }">
    <main v-if="navigationIssue" class="content connection" role="alert">
      <div class="panel">
        <h2>暂时无法打开页面</h2>
        <p>{{ navigationIssue.message }}</p>
        <p>本机演示请确认启动窗口已提示就绪，并使用窗口显示的地址。</p>
        <a :href="navigationIssue.href">重新加载此页</a>
      </div>
    </main>
    <RouterView v-else-if="isLogin" />
    <template v-else>
      <header class="nav">
        <h1>AIOps 智能故障诊断平台</h1>
        <nav>
          <RouterLink to="/overview">总览</RouterLink>
          <RouterLink to="/">健康</RouterLink>
          <RouterLink to="/tasks">任务</RouterLink>
          <RouterLink to="/data">数据</RouterLink>
          <RouterLink to="/processing">数据处理</RouterLink>
          <RouterLink to="/detection">检测</RouterLink>
          <RouterLink to="/analysis">结果分析</RouterLink>
          <RouterLink to="/correlation">关联</RouterLink>
          <RouterLink to="/topology">拓扑</RouterLink>
          <RouterLink to="/knowledge">知识库</RouterLink>
          <RouterLink to="/diagnosis">诊断</RouterLink>
          <RouterLink to="/chat">智能对话</RouterLink>
        </nav>
        <div v-if="username" class="user-box">
          <span class="user-name">{{ username }}</span>
          <button class="logout-btn" @click="logout">退出</button>
        </div>
      </header>
      <main class="content" :class="{ 'content-wide': isWide }">
        <RouterView />
      </main>
    </template>
  </div>
</template>

<style scoped>
.topology-mode { min-height: 100vh; background: #0b1220; }
.topology-mode .nav { background: #101827; border-color: #27354b; backdrop-filter: none; }
.topology-mode .nav h1 { text-shadow: none; }
.topology-mode .nav a { text-shadow: none; color: #8fa2bf; }
.topology-mode .nav a.router-link-active { color: #92c4ee; border-color: #82b3dc; }
.topology-mode .nav a:hover { color: #b8d8f6; }
@media (max-width: 680px) {
  .topology-mode .nav { position: static; flex-wrap: wrap; gap: 12px; padding: 16px; }
  .topology-mode .nav nav { width: 100%; gap: 9px 15px; }
}
.connection {
  max-width: 620px;
  margin: 12vh auto 0;
  line-height: 1.7;
}
.connection h2 { margin-top: 0; }
.connection p { color: var(--text-2); }
.connection a { display: inline-block; padding: 6px 0; }
.user-box {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-left: auto;
  padding-left: 16px;
}
.user-name {
  color: var(--text-2, #a8b3c7);
  font-size: 13px;
}
.logout-btn {
  background: transparent;
  border: 1px solid rgba(148, 163, 184, 0.3);
  color: var(--text-2, #a8b3c7);
  border-radius: 6px;
  padding: 3px 12px;
  font-size: 12px;
  cursor: pointer;
}
.logout-btn:hover {
  border-color: rgba(244, 63, 94, 0.5);
  color: #fda4af;
}
</style>
