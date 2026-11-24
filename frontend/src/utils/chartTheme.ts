/**
 * ECharts 深空主题与按需注册。
 *
 * 只注册本项目用到的图表/组件，避免打包整个 echarts；
 * 所有页面统一通过 BaseChart.vue 挂载，主题名固定为 DEEP_SPACE_THEME。
 */
import * as echarts from 'echarts/core'
import {
  BarChart,
  CustomChart,
  GaugeChart,
  HeatmapChart,
  LineChart,
  PieChart,
  ScatterChart,
} from 'echarts/charts'
import {
  DatasetComponent,
  GraphicComponent,
  GridComponent,
  LegendComponent,
  MarkLineComponent,
  TitleComponent,
  TooltipComponent,
  VisualMapComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([
  LineChart,
  BarChart,
  PieChart,
  HeatmapChart,
  ScatterChart,
  GaugeChart,
  CustomChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  TitleComponent,
  VisualMapComponent,
  GraphicComponent,
  MarkLineComponent,
  DatasetComponent,
  CanvasRenderer,
])

export const DEEP_SPACE_THEME = 'deepspace'

/** 与 style.css 中的深空 token 保持一致。 */
export const PALETTE = [
  '#22d3ee',
  '#a855f7',
  '#60a5fa',
  '#34d399',
  '#fbbf24',
  '#fb7185',
  '#f472b6',
  '#2dd4bf',
]

const AXIS_LINE = '#2a3550'
const SPLIT_LINE = 'rgba(148, 163, 184, 0.12)'
const LABEL_COLOR = '#8ea0bd'

echarts.registerTheme(DEEP_SPACE_THEME, {
  color: PALETTE,
  backgroundColor: 'transparent',
  textStyle: {
    color: '#a8b3c7',
    fontFamily:
      "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif",
  },
  title: {
    textStyle: { color: '#e6edf7', fontWeight: 600 },
    subtextStyle: { color: '#6b7890' },
  },
  legend: {
    textStyle: { color: '#a8b3c7' },
    inactiveColor: '#3a465e',
  },
  tooltip: {
    backgroundColor: 'rgba(8, 13, 26, 0.94)',
    borderColor: 'rgba(34, 211, 238, 0.35)',
    borderWidth: 1,
    textStyle: { color: '#e6edf7', fontSize: 12 },
    axisPointer: {
      lineStyle: { color: 'rgba(34, 211, 238, 0.45)' },
      crossStyle: { color: 'rgba(34, 211, 238, 0.45)' },
    },
  },
  categoryAxis: {
    axisLine: { lineStyle: { color: AXIS_LINE } },
    axisTick: { lineStyle: { color: AXIS_LINE } },
    axisLabel: { color: LABEL_COLOR },
    splitLine: { show: false, lineStyle: { color: SPLIT_LINE } },
  },
  valueAxis: {
    axisLine: { show: false },
    axisTick: { show: false },
    axisLabel: { color: LABEL_COLOR },
    splitLine: { lineStyle: { color: SPLIT_LINE } },
  },
  timeAxis: {
    axisLine: { lineStyle: { color: AXIS_LINE } },
    axisTick: { lineStyle: { color: AXIS_LINE } },
    axisLabel: { color: LABEL_COLOR },
    splitLine: { show: false, lineStyle: { color: SPLIT_LINE } },
  },
  logAxis: {
    axisLine: { lineStyle: { color: AXIS_LINE } },
    axisLabel: { color: LABEL_COLOR },
    splitLine: { lineStyle: { color: SPLIT_LINE } },
  },
  line: {
    symbol: 'circle',
    symbolSize: 6,
    lineStyle: { width: 2 },
  },
  bar: {
    itemStyle: { borderRadius: [3, 3, 0, 0] },
  },
  pie: {
    itemStyle: { borderColor: '#05070f', borderWidth: 2 },
  },
})

/** 纵向渐变填充（面积图/柱状图常用）。 */
export function verticalGradient(from: string, to: string): echarts.graphic.LinearGradient {
  return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
    { offset: 0, color: from },
    { offset: 1, color: to },
  ])
}

export { echarts }
export type { EChartsOption } from 'echarts'
