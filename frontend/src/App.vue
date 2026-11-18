<script setup lang="ts">
import { RouterLink, RouterView } from 'vue-router'
</script>

<template>
  <div class="app">
    <header class="nav">
      <h1>AIOps 智能故障诊断平台</h1>
      <nav>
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
    </header>
    <main class="content">
      <RouterView />
    </main>
  </div>
</template>
