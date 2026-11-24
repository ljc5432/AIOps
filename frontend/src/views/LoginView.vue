<template>
  <div class="login-page">
    <form class="login-card" @submit.prevent="onSubmit">
      <div class="brand">
        <span class="brand-badge">AIOps</span>
        <h1>智能故障诊断平台</h1>
      </div>
      <p class="hint">请使用管理员分配的账号登录</p>

      <label class="field">
        <span>用户名</span>
        <input v-model.trim="username" autocomplete="username" required :disabled="loading" />
      </label>
      <label class="field">
        <span>密码</span>
        <input
          v-model="password"
          type="password"
          autocomplete="current-password"
          required
          :disabled="loading"
        />
      </label>

      <p v-if="error" class="error">{{ error }}</p>
      <button class="submit" type="submit" :disabled="loading || !username || !password">
        {{ loading ? '登录中…' : '登 录' }}
      </button>
    </form>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { login } from '../api/auth'

const router = useRouter()
const route = useRoute()
const username = ref('')
const password = ref('')
const loading = ref(false)
const error = ref('')

async function onSubmit() {
  loading.value = true
  error.value = ''
  try {
    await login(username.value, password.value)
    const redirect = typeof route.query.redirect === 'string' ? route.query.redirect : '/overview'
    router.replace(redirect)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '登录失败'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.login-card {
  width: 380px;
  max-width: 100%;
  background: var(--surface-1, rgba(19, 27, 46, 0.82));
  border: 1px solid var(--border-1, rgba(148, 163, 184, 0.16));
  border-radius: 14px;
  padding: 32px 28px;
  box-shadow: 0 18px 60px rgba(0, 0, 0, 0.45);
}
.brand {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 6px;
}
.brand-badge {
  background: linear-gradient(120deg, rgba(34, 211, 238, 0.2), rgba(59, 130, 246, 0.2));
  border: 1px solid rgba(34, 211, 238, 0.4);
  color: var(--accent-cyan, #22d3ee);
  font-weight: 700;
  font-size: 13px;
  padding: 4px 10px;
  border-radius: 8px;
}
.brand h1 {
  font-size: 17px;
  margin: 0;
  color: var(--text-1, #e6edf7);
}
.hint {
  color: var(--text-2, #a8b3c7);
  font-size: 13px;
  margin: 0 0 22px;
}
.field {
  display: block;
  margin-bottom: 16px;
}
.field span {
  display: block;
  font-size: 13px;
  color: var(--text-2, #a8b3c7);
  margin-bottom: 6px;
}
.field input {
  width: 100%;
  box-sizing: border-box;
  background: rgba(5, 10, 20, 0.6);
  border: 1px solid var(--border-1, rgba(148, 163, 184, 0.2));
  border-radius: 8px;
  color: var(--text-1, #e6edf7);
  font-size: 14px;
  padding: 10px 12px;
  outline: none;
}
.field input:focus {
  border-color: var(--accent-cyan, #22d3ee);
}
.error {
  color: #fda4af;
  font-size: 13px;
  margin: 0 0 12px;
}
.submit {
  width: 100%;
  padding: 11px;
  border: none;
  border-radius: 8px;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
  color: #06121f;
  background: linear-gradient(120deg, #22d3ee, #38bdf8);
}
.submit:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}
</style>
