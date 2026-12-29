export interface TopologyLink { source: string; target: string }
export interface TopologyPosition { x: number; y: number }

/** Collapse directed cycles before ranking, so cyclic and disconnected graphs also get stable positions. */
export function dependencyLayout(ids: string[], links: TopologyLink[]): Map<string, TopologyPosition> {
  const ordered = [...new Set(ids)].sort()
  const outgoing = new Map(ordered.map(id => [id, new Set<string>()]))
  const incoming = new Map(ordered.map(id => [id, new Set<string>()]))
  for (const { source, target } of links) {
    if (!outgoing.has(source) || !outgoing.has(target)) continue
    outgoing.get(source)!.add(target)
    incoming.get(target)!.add(source)
  }

  // Iterative DFS avoids a call-stack limit on long service chains.
  const visited = new Set<string>()
  const finished: string[] = []
  for (const root of ordered) {
    if (visited.has(root)) continue
    visited.add(root)
    const stack = [{ id: root, children: [...outgoing.get(root)!].sort(), index: 0 }]
    while (stack.length) {
      const current = stack[stack.length - 1]
      const next = current.children[current.index++]
      if (next === undefined) {
        finished.push(current.id)
        stack.pop()
      } else if (!visited.has(next)) {
        visited.add(next)
        stack.push({ id: next, children: [...outgoing.get(next)!].sort(), index: 0 })
      }
    }
  }

  const componentOf = new Map<string, number>()
  const components: string[][] = []
  for (const root of finished.reverse()) {
    if (componentOf.has(root)) continue
    const index = components.length
    const members: string[] = []
    const stack = [root]
    componentOf.set(root, index)
    while (stack.length) {
      const id = stack.pop()!
      members.push(id)
      for (const parent of [...incoming.get(id)!].sort()) {
        if (componentOf.has(parent)) continue
        componentOf.set(parent, index)
        stack.push(parent)
      }
    }
    components.push(members.sort())
  }

  const children = components.map(() => new Set<number>())
  const indegree = components.map(() => 0)
  const rank = components.map(() => 0)
  for (const [source, targets] of outgoing) {
    const from = componentOf.get(source)!
    for (const target of targets) {
      const to = componentOf.get(target)!
      if (from === to || children[from].has(to)) continue
      children[from].add(to)
      indegree[to]++
    }
  }
  const queue = components.map((_, i) => i).filter(i => indegree[i] === 0)
  for (let i = 0; i < queue.length; i++) {
    const source = queue[i]
    for (const target of children[source]) {
      rank[target] = Math.max(rank[target], rank[source] + 1)
      if (--indegree[target] === 0) queue.push(target)
    }
  }

  const levels = new Map<number, string[]>()
  for (const id of ordered) {
    const level = rank[componentOf.get(id)!]
    if (!levels.has(level)) levels.set(level, [])
    levels.get(level)!.push(id)
  }
  const positions = new Map<string, TopologyPosition>()
  for (const level of [...levels.keys()].sort((a, b) => a - b)) {
    const members = levels.get(level)!
    const parentY = (id: string) => {
      const previous = [...incoming.get(id)!].map(p => positions.get(p)?.y).filter((y): y is number => y !== undefined)
      return previous.length ? previous.reduce((sum, y) => sum + y, 0) / previous.length : 0
    }
    members.sort((a, b) => parentY(a) - parentY(b) || a.localeCompare(b))
    members.forEach((id, row) => positions.set(id, { x: level * 256, y: (row - (members.length - 1) / 2) * 132 }))
  }
  return positions
}
