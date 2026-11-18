/** 把内部 ID（prefix_<32位hex>）截断为可读形式，完整值通过 title 悬浮展示。 */
export function shortId(id: string | null | undefined): string {
  if (!id) return '—'
  const idx = id.indexOf('_')
  if (idx < 0) return id.length > 16 ? `${id.slice(0, 16)}…` : id
  const prefix = id.slice(0, idx)
  const rest = id.slice(idx + 1)
  return rest.length > 8 ? `${prefix}_${rest.slice(0, 8)}…` : id
}

export type StatusTone = 'gray' | 'blue' | 'green' | 'amber' | 'red' | 'purple'

/** 任务状态 → 中文标签 + 徽章色调，跨页面统一。 */
export function statusMeta(status: string | null | undefined): {
  label: string
  tone: StatusTone
} {
  switch (status) {
    case 'SUCCEEDED':
      return { label: '成功', tone: 'green' }
    case 'PARTIAL_SUCCEEDED':
      return { label: '部分成功', tone: 'amber' }
    case 'FAILED':
      return { label: '失败', tone: 'red' }
    case 'RUNNING':
      return { label: '运行中', tone: 'blue' }
    case 'QUEUED':
      return { label: '已排队', tone: 'blue' }
    case 'CANCELED':
      return { label: '已取消', tone: 'purple' }
    case 'TIMED_OUT':
      return { label: '超时', tone: 'purple' }
    case 'PENDING':
      return { label: '等待中', tone: 'gray' }
    default:
      return { label: status || '未知', tone: 'gray' }
  }
}
