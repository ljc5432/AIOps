import test from 'node:test'
import assert from 'node:assert/strict'
import { dependencyLayout } from '../src/utils/topologyLayout.ts'

test('caller-to-dependency order is left to right, including a branching service', () => {
  const positions = dependencyLayout(['gateway', 'order', 'inventory', 'payment', 'db'], [
    { source: 'gateway', target: 'order' }, { source: 'order', target: 'inventory' },
    { source: 'order', target: 'payment' }, { source: 'payment', target: 'db' },
  ])
  assert.ok(positions.get('gateway')!.x < positions.get('order')!.x)
  assert.ok(positions.get('order')!.x < positions.get('payment')!.x)
  assert.ok(positions.get('payment')!.x < positions.get('db')!.x)
  assert.equal(positions.get('inventory')!.x, positions.get('payment')!.x)
  assert.ok(Math.abs(positions.get('inventory')!.y - positions.get('payment')!.y) >= 88)
})

test('cycles, self-loops and disconnected services all receive distinct finite positions', () => {
  const positions = dependencyLayout(['a', 'b', 'c', 'isolated'], [
    { source: 'a', target: 'b' }, { source: 'b', target: 'a' },
    { source: 'b', target: 'c' }, { source: 'c', target: 'c' },
    { source: 'missing', target: 'a' },
  ])
  assert.equal(positions.size, 4)
  assert.equal(positions.get('a')!.x, positions.get('b')!.x)
  assert.ok(positions.get('b')!.x < positions.get('c')!.x)
  assert.equal(new Set([...positions.values()].map(p => `${p.x},${p.y}`)).size, 4)
  assert.ok([...positions.values()].every(p => Number.isFinite(p.x) && Number.isFinite(p.y)))
})

test('layout is stable when the API returns nodes and links in a different order', () => {
  const ids = ['入口', '订单', '支付', '库存']
  const links = [{ source: '入口', target: '订单' }, { source: '订单', target: '支付' }, { source: '订单', target: '库存' }]
  const a = [...dependencyLayout(ids, links)].sort()
  const b = [...dependencyLayout([...ids].reverse(), [...links, links[0]].reverse())].sort()
  assert.deepEqual(a, b)
  assert.equal(dependencyLayout([], []).size, 0)
})
