import { test } from 'node:test'
import assert from 'node:assert/strict'
import { decide, verifyCoverage, HORIZON_MS, COOLDOWN_MS, STALL_MS } from '../src/decide.js'

const H = 3_600_000
const NOW = Date.parse('2026-12-01T21:45:00Z') // 4:45 PM ET
const game = (id, tip, away = 'IND', home = 'CLE') => ({ game_id: id, date_utc: tip, away: { abbreviation: away }, home: { abbreviation: home } })
const schedule = (games, generated = NOW - H) => ({ generated_at: new Date(generated).toISOString(), n_games: games.length, games })
const projections = (ids, generated = NOW - H) => ({ generated_at_utc: new Date(generated).toISOString(), games: ids.map((id) => ({ game_id: id })) })
const idle = { active: [] }
const fresh = { lastDispatchAt: null, dispatchesAt: [], alerts: {} }

test('dispatches when an eligible unstarted game has no projection', () => {
  const plan = decide({ now: NOW, schedule: schedule([game('401910070', '2026-12-02T00:30:00Z')]), projections: projections([]), runs: idle, state: fresh })
  assert.equal(plan.action, 'dispatch')
  assert.deepEqual(plan.missing.map((g) => g.id), ['401910070'])
})

test('a game tipping off exactly 14 hours away is eligible; 14h + 1 minute is not', () => {
  const exact = decide({ now: NOW, schedule: schedule([game('1000001', new Date(NOW + HORIZON_MS).toISOString())]), projections: projections([]), runs: idle, state: fresh })
  const beyond = decide({ now: NOW, schedule: schedule([game('1000002', new Date(NOW + HORIZON_MS + 60_000).toISOString())]), projections: projections([]), runs: idle, state: fresh })
  assert.equal(exact.action, 'dispatch')
  assert.equal(beyond.action, 'none')
})

test('a game already started is never dispatched for', () => {
  const plan = decide({ now: NOW, schedule: schedule([game('1000003', '2026-12-01T20:00:00Z')]), projections: projections([]), runs: idle, state: fresh })
  assert.equal(plan.action, 'none')
})

test('an issued game is not dispatched for again', () => {
  const plan = decide({ now: NOW, schedule: schedule([game('401910068', '2026-12-02T00:00:00Z')]), projections: projections(['401910068']), runs: idle, state: fresh })
  assert.equal(plan.action, 'none')
})

test('a queued or running run covers the gap, so no second dispatch', () => {
  const runs = { active: [{ id: 9, status: 'queued', started_at: new Date(NOW - 5 * 60_000).toISOString() }] }
  const plan = decide({ now: NOW, schedule: schedule([game('401910070', '2026-12-02T00:30:00Z')]), projections: projections([]), runs, state: fresh })
  assert.equal(plan.action, 'none')
  assert.match(plan.reason, /already queued/)
})

test('cooldown blocks a repeat dispatch inside an hour', () => {
  const state = { ...fresh, lastDispatchAt: NOW - COOLDOWN_MS + 60_000 }
  const plan = decide({ now: NOW, schedule: schedule([game('401910070', '2026-12-02T00:30:00Z')]), projections: projections([]), runs: idle, state })
  assert.equal(plan.action, 'none')
})

test('the daily dispatch cap stops a storm and raises one alert', () => {
  const state = { ...fresh, dispatchesAt: [1, 2, 3, 4, 5, 6].map((i) => NOW - i * 60_000) }
  const plan = decide({ now: NOW, schedule: schedule([game('401910070', '2026-12-02T00:30:00Z')]), projections: projections([]), runs: idle, state })
  assert.equal(plan.action, 'alert')
  assert.equal(plan.alerts[0].key, 'dispatch-limit')
})

test('a run in progress longer than 45 minutes is reported as stalled, not re-dispatched', () => {
  const runs = { active: [{ id: 7, status: 'in_progress', started_at: new Date(NOW - STALL_MS - 60_000).toISOString() }] }
  const plan = decide({ now: NOW, schedule: schedule([game('401910070', '2026-12-02T00:30:00Z')]), projections: projections([]), runs, state: fresh })
  assert.equal(plan.action, 'alert')
  assert.equal(plan.alerts[0].key, 'stalled-run')
})

test('a stale schedule from a missed run warns but still allows recovery', () => {
  const plan = decide({ now: NOW, schedule: schedule([game('401910070', '2026-12-02T00:30:00Z')], NOW - 40 * H), projections: projections([]), runs: idle, state: fresh })
  assert.equal(plan.action, 'dispatch')
  assert.equal(plan.alerts[0].key, 'stale-warning')
})

test('a stale projections file never blocks recovery', () => {
  const plan = decide({ now: NOW, schedule: schedule([game('401910070', '2026-12-02T00:30:00Z')]), projections: projections([], NOW - 60 * H), runs: idle, state: fresh })
  assert.equal(plan.action, 'dispatch')
})

test('malformed artifacts are never used to dispatch', () => {
  const bad = decide({ now: NOW, schedule: { generated_at: new Date(NOW).toISOString(), games: [{ game_id: 'abc', date_utc: 'x' }] }, projections: projections([]), runs: idle, state: fresh })
  assert.equal(bad.action, 'alert')
})

test('an unparseable projections file is treated as unusable, not as empty', () => {
  const plan = decide({ now: NOW, schedule: schedule([game('401910070', '2026-12-02T00:30:00Z')]), projections: { games: [] }, runs: idle, state: fresh })
  assert.equal(plan.action, 'alert')
})

test('verifyCoverage reports the games still missing after a run finished', () => {
  const missing = verifyCoverage({ now: NOW, schedule: schedule([game('401910070', '2026-12-02T00:30:00Z'), game('401910071', '2026-12-02T01:00:00Z')]), projections: projections(['401910070']) })
  assert.deepEqual(missing.map((g) => g.id), ['401910071'])
})

test('missed-run recovery: after a silent gap, the next pass dispatches once for everything waiting', () => {
  const games = [game('401910070', '2026-12-02T00:30:00Z'), game('401910071', '2026-12-02T01:00:00Z'), game('401910075', '2026-12-02T03:00:00Z')]
  const plan = decide({ now: NOW, schedule: schedule(games), projections: projections([]), runs: idle, state: fresh })
  assert.equal(plan.action, 'dispatch')
  assert.equal(plan.missing.length, 3)
})

test('a game starting within ten minutes is not worth a run', () => {
  const soon = new Date(NOW + 5 * 60_000).toISOString()
  const plan = decide({ now: NOW, schedule: schedule([game('1000009', soon)]), projections: projections([]), runs: idle, state: fresh })
  assert.equal(plan.action, 'none')
  assert.match(plan.reason, /too close/)
})

test('a far game still dispatches when a nearly-started one is also missing', () => {
  const games = [game('1000010', new Date(NOW + 5 * 60_000).toISOString()), game('1000011', '2026-12-02T01:00:00Z')]
  const plan = decide({ now: NOW, schedule: schedule(games), projections: projections([]), runs: idle, state: fresh })
  assert.equal(plan.action, 'dispatch')
})
