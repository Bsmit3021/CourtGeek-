import { test } from 'node:test'
import assert from 'node:assert/strict'
import { decide, HORIZON_MS } from '../src/decide.js'

const sched = (tip, at) => ({ generated_at: new Date(at).toISOString(), n_games: 1, games: [{ game_id: '401910068', date_utc: tip, away: { abbreviation: 'IND' }, home: { abbreviation: 'CLE' } }] })
const run = (now, tip) => decide({ now: Date.parse(now), schedule: sched(tip, Date.parse(now) - 3_600_000), projections: { generated_at_utc: new Date(Date.parse(now) - 3_600_000).toISOString(), games: [] }, runs: { active: [] }, state: { dispatchesAt: [], alerts: {} } })

test('7:00 PM ET tip-off (00:00Z the next day) is eligible when the clock reads 4:45 PM ET', () => {
  assert.equal(run('2026-12-01T21:45:00Z', '2026-12-02T00:00:00Z').action, 'dispatch')
})

test('the same game is excluded once it has started, judged in UTC not in local date', () => {
  // 7:00 PM ET Dec 1 == 00:00Z Dec 2: at 00:01Z it has started.
  assert.equal(run('2026-12-02T00:01:00Z', '2026-12-02T00:00:00Z').action, 'none')
})

test('a game on the next Eastern day is judged by instant, so the date boundary is not used', () => {
  // 11:00 PM ET Dec 1 == 04:00Z Dec 2, eligible from 14:00Z Dec 1 (14h before).
  assert.equal(run('2026-12-01T13:59:00Z', '2026-12-02T04:00:00Z').action, 'none')
  assert.equal(run('2026-12-01T14:00:00Z', '2026-12-02T04:00:00Z').action, 'dispatch')
})

test('the Eastern clock change does not shift the window: 14 hours is 14 hours in UTC', () => {
  const tip = '2027-03-14T07:00:00Z' // 3:00 AM ET, the morning after clocks spring forward
  const edge = new Date(Date.parse(tip) - HORIZON_MS)
  assert.equal(run(edge.toISOString(), tip).action, 'dispatch')
  assert.equal(run(new Date(edge.getTime() - 1000).toISOString(), tip).action, 'none')
})
