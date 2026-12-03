import { previousEasternDay, scorePropPerformance, type PropArchive } from '@/lib/dailyPropPerformance'
import type { PublicGame } from '@/lib/betaForecastSchema'

const day = '2026-12-01'
const tipoff = '2026-12-02T00:00:00Z'
const game = { game_id: '1', tipoff_utc: tipoff, timing: { mode: 'pregame', issued_at_utc: '2026-12-01T18:00:00Z' }, players: [
  { athlete_id: '10', stats: { pts: { value: 25 }, reb: { value: 7 }, ast: { value: 5 } } },
  { athlete_id: '11', stats: { pts: { value: 15 }, reb: { value: 8 }, ast: { value: 2 } } },
] } as unknown as PublicGame
const archive: PropArchive = { day, games: [{ game_id: '1', captured_at: '2026-12-01T16:00:00Z', lines: [
  { athlete_id: '10', stat: 'pts', book: 'a', line: 20.5 },
  { athlete_id: '10', stat: 'pts', book: 'b', line: 22.5 },
  { athlete_id: '10', stat: 'pts', book: 'b', line: 22.5 },
  { athlete_id: '10', stat: 'reb', book: 'a', line: 8.5 },
  { athlete_id: '10', stat: 'ast', book: 'a', line: 5 },
  { athlete_id: '11', stat: 'pts', book: 'a', line: 12.5 },
] }] }
const history = { 'espn:10': { observations: [{ game_id: '1', date_utc: tipoff, pts: 28, reb: 10, ast: 6 }] } }
const forecasts = new Map([['1', { game }]])

test('grades one median line per player-stat and omits missing and tied predictions', () => {
  expect(scorePropPerformance(day, archive, forecasts, history).stats).toEqual({
    pts: { correct: 1, incorrect: 0 }, reb: { correct: 0, incorrect: 1 }, ast: { correct: 0, incorrect: 0 },
  })
})
test('post-tipoff lines are never scored', () => {
  const late = { day, games: [{ ...archive.games[0], captured_at: tipoff }] }
  expect(scorePropPerformance(day, late, forecasts, history).stats.pts.correct).toBe(0)
})
test('previous day follows Eastern calendar, not UTC', () => {
  expect(previousEasternDay(Date.parse('2026-12-02T03:00:00Z'))).toBe('2026-11-30')
})
