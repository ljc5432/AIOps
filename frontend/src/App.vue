<script setup lang="ts">
import { computed, ref } from 'vue'
import { RouterLink, RouterView, useRoute, useRouter } from 'vue-router'
import { clearToken } from './api/client'

const route = useRoute()
const router = useRouter()
const isWide = computed(() => route.name === 'overview')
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
  <div class="app">
    <RouterView v-if="isLogin" />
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
