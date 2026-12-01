import { test } from 'node:test'
import assert from 'node:assert/strict'
import { runOnce } from '../src/index.js'

// A mocked GitHub: files and runs are fixtures, and every call is recorded.
function github({ schedule, projections, runs = [] }) {
  const calls = []
  const fetchFn = async (url, init = {}) => {
    calls.push({ method: init.method ?? 'GET', url })
    const json = (body, status = 200) => new Response(typeof body === 'string' ? body : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
    if (url.includes('/contents/backend/data/predictions/game_forecasts.json')) return json(JSON.stringify(schedule))
    if (url.includes('/contents/backend/data/courtgeek/forecast_lab.json')) return json(JSON.stringify(projections))
    if (url.includes('/actions/workflows/forecast_lab.yml/runs')) return json({ workflow_runs: runs })
    if (init.method === 'POST' && url.endsWith('/dispatches')) return new Response(null, { status: 204 })
    if (init.method === 'POST' && url.endsWith('/issues')) return json({ number: 1 }, 201)
    return json({ status: 'completed', conclusion: 'success' })
  }
  return { fetchFn, calls }
}
function kv(initial = null) {
  let value = initial
  return {
    get: async (_k, type) => (type === 'json' && value ? JSON.parse(value) : value),
    put: async (_k, v) => { value = v },
  }
}
const NOW = Date.parse('2026-12-01T21:45:00Z')
const schedule = { generated_at: '2026-12-01T21:40:00Z', n_games: 1, games: [{ game_id: '401910070', date_utc: '2026-12-02T00:30:00Z', away: { abbreviation: 'ATL' }, home: { abbreviation: 'MIA' } }] }
const projections = { generated_at_utc: '2026-12-01T21:46:01Z', games: [] }
const env = (over = {}) => ({ GITHUB_TOKEN: 'test', REPO_OWNER: 'o', REPO_NAME: 'r', BRANCH: 'main', DRY_RUN: 'false', STATE: kv(), ...over })

test('dry run dispatches nothing and writes no state', async () => {
  const gh = github({ schedule, projections })
  const e = env({ DRY_RUN: 'true' })
  const plan = await runOnce(e, gh.fetchFn, NOW)
  assert.equal(plan.action, 'dispatch')
  assert.equal(gh.calls.filter((c) => c.method === 'POST' && c.url.endsWith('/dispatches')).length, 0)
})

test('a live pass dispatches once, then records the state', async () => {
  const gh = github({ schedule, projections })
  const e = env()
  await runOnce(e, gh.fetchFn, NOW)
  const posts = gh.calls.filter((c) => c.method === 'POST' && c.url.endsWith('/dispatches'))
  assert.equal(posts.length, 1)
  const state = await e.STATE.get('state', 'json')
  assert.equal(state.lastDispatchAt, NOW)
})

test('a second pass inside the cooldown does not dispatch again (duplicate-dispatch guard)', async () => {
  const gh = github({ schedule, projections })
  const e = env()
  await runOnce(e, gh.fetchFn, NOW)
  await runOnce(e, gh.fetchFn, NOW + 30 * 60_000)
  assert.equal(gh.calls.filter((c) => c.method === 'POST' && c.url.endsWith('/dispatches')).length, 1)
})

test('a run already queued from the schedule is respected', async () => {
  const gh = github({ schedule, projections, runs: [{ id: 5, status: 'queued', created_at: new Date(NOW - 60_000).toISOString() }] })
  await runOnce(env(), gh.fetchFn, NOW)
  assert.equal(gh.calls.filter((c) => c.method === 'POST' && c.url.endsWith('/dispatches')).length, 0)
})

test('a GitHub 500 is retried once, then surfaces as an error', async () => {
  let attempts = 0
  const fetchFn = async (url, init = {}) => {
    if (url.includes('/contents/')) { attempts += 1; return new Response('boom', { status: 500 }) }
    return new Response('{}', { status: 200 })
  }
  await assert.rejects(runOnce(env(), fetchFn, NOW), /failed: 500/)
  assert.equal(attempts, 4) // two file reads, each retried once
})

test('an alert is raised once inside the six-hour dedupe window', async () => {
  const bad = { ...schedule, generated_at: '2026-11-01T00:00:00Z' }
  const gh = github({ schedule: bad, projections })
  const e = env()
  await runOnce(e, gh.fetchFn, NOW)
  await runOnce(e, gh.fetchFn, NOW + 60_000)
  assert.equal(gh.calls.filter((c) => c.method === 'POST' && c.url.endsWith('/issues')).length, 1)
})

test('dry run makes no GitHub writes and no state writes, not even alerts', async () => {
  const writes = []
  const gh = github({ schedule: { ...schedule, generated_at: '2026-10-01T00:00:00Z' }, projections })
  const fetchFn = async (url, init = {}) => { if (init.method && init.method !== 'GET') writes.push(init.method + ' ' + url); return gh.fetchFn(url, init) }
  let puts = 0
  const e = env({ DRY_RUN: 'true', STATE: { get: async () => null, put: async () => { puts += 1 } } })
  await runOnce(e, fetchFn, NOW)
  assert.deepEqual(writes, [])
  assert.equal(puts, 0)
})

test('a dispatch is recorded before GitHub is called, so a lost reply still holds the cooldown', async () => {
  const order = []
  const gh = github({ schedule, projections })
  const fetchFn = async (url, init = {}) => {
    if (init.method === 'POST' && url.endsWith('/dispatches')) { order.push('dispatch'); throw new Error('network reset') }
    return gh.fetchFn(url, init)
  }
  const store = kv(); const put = store.put; store.put = async (k, v) => { order.push('state'); return put(k, v) }
  const e = env({ STATE: store })
  await assert.rejects(runOnce(e, fetchFn, NOW), /network reset/)
  assert.deepEqual(order, ['state', 'dispatch'])
  assert.equal((await e.STATE.get('state', 'json')).lastDispatchAt, NOW)
})

test('an ambiguous dispatch failure (5xx) is never retried, so GitHub cannot receive two dispatches', async () => {
  let posts = 0
  const gh = github({ schedule, projections })
  const fetchFn = async (url, init = {}) => {
    if (init.method === 'POST' && url.endsWith('/dispatches')) { posts += 1; return new Response('oops', { status: 502 }) }
    return gh.fetchFn(url, init)
  }
  await assert.rejects(runOnce(env(), fetchFn, NOW), /failed: 502/)
  assert.equal(posts, 1)
})

test('expired credentials stop the pass with no dispatch and no state change', async () => {
  const fetchFn = async () => new Response('{"message":"Bad credentials"}', { status: 401 })
  let puts = 0
  const e = env({ STATE: { get: async () => null, put: async () => { puts += 1 } } })
  await assert.rejects(runOnce(e, fetchFn, NOW), /failed: 401/)
  assert.equal(puts, 0)
})

test('an imminent tip-off with a queued run in flight does not dispatch a second run', async () => {
  const gh = github({ schedule, projections, runs: [{ id: 3, status: 'in_progress', created_at: new Date(NOW - 60_000).toISOString() }] })
  await runOnce(env(), gh.fetchFn, NOW)
  assert.equal(gh.calls.filter((c) => c.method === 'POST').length, 0)
})
