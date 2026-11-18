<script setup lang="ts">
import { computed, ref } from 'vue'
import { http } from '../api/client'

const result = ref<unknown>(null)
const error = ref('')

const formattedResult = computed(() =>
  result.value == null ? '' : JSON.stringify(result.value, null, 2),
)

async function check() {
  error.value = ''
  try {
    result.value = await http('/health')
  } catch (e: unknown) {
    error.value = (e as Error).message
  }
}
</script>

<template>
  <section>
    <h2>后端健康检查</h2>
    <div class="panel">
      <div class="row">
        <button @click="check">检查 /health</button>
        <span v-if="result" class="status-ok">
          <span class="dot dot-green"></span>后端响应正常
        </span>
      </div>
      <p v-if="error" class="err">{{ error }}</p>
      <pre v-if="result">{{ formattedResult }}</pre>
    </div>
  </section>
</template>

<style scoped>
.status-ok {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: #166534;
  font-weight: 600;
  font-size: 14px;
}
.dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  display: inline-block;
}
.dot-green {
  background: #22c55e;
  box-shadow: 0 0 0 3px #dcfce7;
}
</style>
