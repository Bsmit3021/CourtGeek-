import { confirmedUnavailable, postponedProjectionGame, todaysProjectionGames } from '@/lib/projectionAvailability'
import type { PublicGame, PublicPlayer } from '@/lib/betaForecastSchema'
import type { InjuryEntry, InjuryReportData } from '@/lib/espn'
import type { LiveScore } from '@/lib/espnLive'

const p = { athlete_id: '1966', name: 'Example Player', team: 'LAL' } as PublicPlayer
const game = { game_id: '401', tipoff_utc: '2026-12-03T01:00:00Z', home: 'LAL', away: 'BOS', players: [p] } as PublicGame
const entry = { athleteId: '1966', player: p.name, status: 'Out', detail: null, position: null, returnDate: null, date: null } as InjuryEntry
const report = (entries: InjuryEntry[]): InjuryReportData => ({ status: 'available', teams: [{ teamId: '13', displayName: 'Los Angeles Lakers', entries, coverage: 'complete' }] })

test.each(['Out', 'Suspension', 'Inactive', 'Not With Team', 'Rest'])('hides confirmed status %s', status => {
  expect(confirmedUnavailable(p, game, report([{ ...entry, status }]))).toBe(true)
})
test.each(['Questionable', 'Doubtful', 'Day-To-Day', 'Probable', 'Available'])('does not mistake %s for confirmed absence', status => {
  expect(confirmedUnavailable(p, game, report([{ ...entry, status }]))).toBe(false)
})
test('uses exact athlete identity and does not hide on a conflicting or unavailable report', () => {
  expect(confirmedUnavailable(p, game, report([{ ...entry, athleteId: '3975' }]))).toBe(false)
  expect(confirmedUnavailable(p, game, report([entry, { ...entry, status: 'Available' }]))).toBe(false)
  expect(confirmedUnavailable(p, game, null)).toBe(false)
})
test('filters to today and retains the current slate until 1 AM Eastern', () => {
  const future = { ...game, game_id: '402', tipoff_utc: '2026-12-04T01:00:00Z' }
  expect(todaysProjectionGames([game, future], Date.parse('2026-12-03T05:30:00Z'))).toEqual([game])
  expect(todaysProjectionGames([game, future], Date.parse('2026-12-03T06:00:00Z'))).toEqual([future])
})
test('excludes a confirmed postponed game, not a missing scoreboard row', () => {
  expect(postponedProjectionGame(game, [{ id: game.game_id, state: 'post', completed: false } as LiveScore])).toBe(true)
  expect(postponedProjectionGame(game, null)).toBe(false)
})
