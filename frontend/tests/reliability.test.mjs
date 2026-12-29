import test from 'node:test'
import assert from 'node:assert/strict'
import { buildSync } from 'esbuild'

const bundle = buildSync({
  stdin: { contents: "export { http, HttpError } from './src/api/client.ts'; export { startTaskPolling } from './src/utils/taskPolling.ts'", resolveDir: process.cwd() },
  bundle: true, write: false, format: 'esm', platform: 'node',
  define: { 'import.meta.env.VITE_API_BASE': "''" },
}).outputFiles[0].text
const { http, startTaskPolling } = await import('data:text/javascript;base64,' + Buffer.from(bundle).toString('base64'))

let timers, now, sequence
const settle = async () => { for (let i = 0; i < 30; i++) await Promise.resolve() }
function setup() {
  timers = new Map(); now = 0; sequence = 0
  globalThis.window = {
    setTimeout: (fn, delay) => { const id = ++sequence; timers.set(id, { fn, at: now + delay }); return id },
    clearTimeout: (id) => timers.delete(id),
  }
  globalThis.document = { hidden: false }
  globalThis.localStorage = { getItem: () => '', setItem() {}, removeItem() {} }
  globalThis.location = { pathname: '/', href: '/' }
}
async function nextTimer() {
  assert.ok(timers.size, 'expected a scheduled retry or poll')
  const [id, timer] = [...timers.entries()].sort((a, b) => a[1].at - b[1].at)[0]
  timers.delete(id); now = timer.at; timer.fn(); await settle()
}

test('uncertain POST retries and a later manual retry retain the same idempotency key', async () => {
  setup()
  const keys = []
  globalThis.fetch = async (_url, init) => { keys.push(init.headers.get('Idempotency-Key')); throw new TypeError('offline') }
  const body = { method: 'POST', body: '{"input":{"test":"manual"}}' }
  const first = http('/api/tasks', body).catch((error) => error)
  await settle(); await nextTimer(); await nextTimer()
  assert.ok(await first instanceof TypeError)
  globalThis.fetch = async (_url, init) => {
    keys.push(init.headers.get('Idempotency-Key'))
    return new Response('{"task_id":"accepted"}', { status: 202 })
  }
  assert.equal((await http('/api/tasks', body)).task_id, 'accepted')
  assert.equal(keys.length, 4)
  assert.equal(new Set(keys).size, 1)
  assert.ok(keys[0])
})

test('429 honors Retry-After and a manual abort does not retry', async () => {
  setup()
  let calls = 0
  globalThis.fetch = async () => ++calls === 1
    ? new Response('{}', { status: 429, headers: { 'Retry-After': '3' } })
    : new Response('{}')
  const result = http('/api/tasks?limit=20')
  await settle()
  assert.equal(calls, 1)
  await nextTimer(); await result
  assert.ok(now >= 3000)
  assert.equal(calls, 2)
  const controller = new AbortController(); controller.abort()
  globalThis.fetch = async (_url, init) => { calls++; init.signal.throwIfAborted() }
  await assert.rejects(http('/api/tasks', { signal: controller.signal }), { name: 'AbortError' })
  assert.equal(calls, 3)
  assert.equal(timers.size, 0)
})

test('polling never overlaps requests, pauses in background and stops on terminal state', async () => {
  setup()
  let calls = 0, resolveRequest
  globalThis.fetch = () => { calls++; return new Promise((resolve) => { resolveRequest = resolve }) }
  const statuses = []
  const stop = startTaskPolling('one', (task) => statuses.push(task.status), (error) => { throw error })
  await nextTimer()
  assert.equal(calls, 1)
  assert.equal(timers.size, 1, 'only the request deadline is scheduled while fetch is unresolved')
  resolveRequest(new Response('{"status":"RUNNING"}'))
  await settle()
  document.hidden = true
  await nextTimer()
  assert.equal(calls, 1)
  document.hidden = false
  await nextTimer()
  assert.equal(calls, 2)
  resolveRequest(new Response('{"status":"SUCCEEDED"}'))
  await settle()
  assert.deepEqual(statuses, ['RUNNING', 'SUCCEEDED'])
  assert.equal(timers.size, 0)
  stop()
})
