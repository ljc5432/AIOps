import type { DetectionMetrics } from '../api/detection'

export function evaluationCount(value: unknown): number | null {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0 ? value : null
}

/** 只对本次运行与真值对齐的样本作说明，保留真实的零值。 */
export function evaluationNote(metrics: DetectionMetrics | null | undefined): string {
  if (!metrics) return ''
  const matched = evaluationCount(metrics.matched)
  const scope = matched === 0
    ? '本次运行没有与真值匹配的样本，无法据此判断检测效果。'
    : `评价仅适用于本次运行中与真值匹配的${matched === null ? '' : ` ${matched} 条`}样本。`
  const tp = evaluationCount(metrics.tp) ?? '—'
  const fp = evaluationCount(metrics.fp) ?? '—'
  const fn = evaluationCount(metrics.fn) ?? '—'
  return `检出异常（TP）${tp}，误报（FP）${fp}，漏报（FN）${fn}。${scope}`
}
