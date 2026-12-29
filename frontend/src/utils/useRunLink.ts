import { watch, type Ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

function isRunId(value: unknown): value is string {
  return typeof value === 'string' && /^[A-Za-z0-9_-]{1,128}$/.test(value)
}

/** 总览可能指向列表第一页以外的运行。用链接里的编号直接读取详情。 */
export function useRunLink(selected: Ref<string | null>, select: (id: string) => Promise<void>) {
  const route = useRoute()
  const router = useRouter()
  const page = route.name

  function requestedRun() {
    const id = route.query.run
    if (id === undefined) return undefined
    if (!isRunId(id)) {
      throw new Error('链接中的运行编号无效，请从总览重新打开。')
    }
    return id
  }

  // 用户在详情页切换记录时保持已有链接和当前记录一致，不增加浏览历史。
  watch(selected, id => {
    if (route.name !== page || !id || route.query.run === undefined || route.query.run === id) return
    void router.replace({ query: { ...route.query, run: id }, hash: route.hash })
  })
  watch(() => route.query.run, value => {
    if (route.name !== page || !value || value === selected.value) return
    if (isRunId(value)) void select(value)
  })
  return requestedRun
}
