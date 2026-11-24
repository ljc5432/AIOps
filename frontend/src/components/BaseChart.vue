<script setup lang="ts">
/**
 * ECharts 薄封装：负责 init / setOption / resize / dispose。
 * 业务页面只传 option，不需要关心实例生命周期。
 */
import { onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { DEEP_SPACE_THEME, echarts, type EChartsOption } from '../utils/chartTheme'

const props = withDefaults(
  defineProps<{
    option: EChartsOption
    height?: number
    loading?: boolean
  }>(),
  { height: 300, loading: false },
)

const el = ref<HTMLDivElement | null>(null)
const chart = shallowRef<echarts.ECharts | null>(null)
let observer: ResizeObserver | null = null

function render() {
  // notMerge=true：切换数据集/运行时不残留上一次的 series
  chart.value?.setOption(props.option, true)
}

function syncLoading() {
  if (!chart.value) return
  if (props.loading) {
    chart.value.showLoading('default', {
      text: '',
      color: '#22d3ee',
      maskColor: 'rgba(5, 7, 15, 0.35)',
      spinnerRadius: 12,
      lineWidth: 2,
    })
  } else {
    chart.value.hideLoading()
  }
}

onMounted(() => {
  if (!el.value) return
  chart.value = echarts.init(el.value, DEEP_SPACE_THEME, { renderer: 'canvas' })
  render()
  syncLoading()
  observer = new ResizeObserver(() => chart.value?.resize())
  observer.observe(el.value)
})

watch(() => props.option, render, { deep: true })
watch(() => props.loading, syncLoading)

onBeforeUnmount(() => {
  observer?.disconnect()
  observer = null
  chart.value?.dispose()
  chart.value = null
})
</script>

<template>
  <div ref="el" class="base-chart" :style="{ height: height + 'px' }"></div>
</template>

<style scoped>
.base-chart {
  width: 100%;
}
</style>
