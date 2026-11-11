import { selectAllPlayersToday } from '@/lib/allPlayersToday'
import type { PlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'
import type { RosterIndex } from '@/lib/courtgeekRosterIndex'

const slate = [{ game_id: 'g1', date_utc: '2026-11-11T00:00:00Z', home: { abbreviation: 'BOS' }, away: { abbreviation: 'NYK' } }]
const roster = { season: 2027, retrievedAt: '2026-11-10T12:00:00Z', players: [
  { id: '1', name: 'Home Guard', team: 'BOS', position: 'G' },
  { id: '2', name: 'Away Wing', team: 'NYK', position: 'F' },
  { id: '3', name: 'Idle Center', team: 'LAL', position: 'C' },
] } as RosterIndex
const obs = (pts: Array<number | null>) => pts.map((p, i) => ({ game_id: `p${i}`, date_utc: `2026-10-${String(10 + i).padStart(2, '0')}T00:00:00Z`, pts: p, reb: 5, ast: null }))
const history = { generated_at: '2026-11-10T09:00:00Z', players: {
  'espn:1': { completed_observations: 40, observations: obs([10, 20, 20, 30, 5, 25, 20, null, 22, 18, 21, 19]) },
} } as unknown as PlayerHistoryArtifact
const props = { schema_version: 1, generated_at: '2026-11-10T15:00:00Z', players: {
  '1': [
    { game_id: 'g1', market: 'player_points', line: 20.5 }, { game_id: 'g1', market: 'player_points', line: 20.5 },
    { game_id: 'g1', market: 'player_points', line: 19.5 }, { game_id: 'g1', market: 'player_rebounds', line: 5 },
    { game_id: 'other', market: 'player_assists', line: 6.5 },
  ],
} }

test('only slate players, with the most-listed line for this game and counts of past games', () => {
  const out = selectAllPlayersToday(slate, roster, history, props)
  expect(out.players.map(p => p.athleteId)).toEqual(['1', '2'])
  const [guard] = out.players
  expect(guard).toMatchObject({ team: 'BOS', opponent: 'NYK', home: true, gamesObserved: 40 })
  expect(guard.markets.pts).toMatchObject({ line: 20.5, books: 2 })
  // L10 window = last ten games: 20,30,5,25,20,null,22,18,21,19 -> 4 over, 5 under, 1 missing.
  expect(guard.markets.pts.l10).toMatchObject({ over: 4, under: 5, push: 0, sample: 9, missing: 1 })
  expect(guard.markets.pts.l5).toMatchObject({ over: 2, under: 2, sample: 4, missing: 1 })
  expect(guard.markets.pts.values).toHaveLength(10)
  // An exact match is a push, in the sample but neither over nor under.
  expect(guard.markets.reb.l10).toMatchObject({ over: 0, under: 0, push: 10, sample: 10 })
  expect(out.oddsGeneratedAt).toBe('2026-11-10T15:00:00Z')
})

test('a market nobody lists for this game stays null, with no hit rate; odds for other games are ignored', () => {
  const out = selectAllPlayersToday(slate, roster, history, props)
  expect(out.players[0].markets.ast).toMatchObject({ line: null, books: 0, l5: null, l10: null })
  expect(out.players[1].markets.pts).toMatchObject({ line: null, l10: null, values: [] })
  expect(out.players[1].gamesObserved).toBe(0)
})

test('no odds file, a wrong schema, or no roster never invents a line or a player', () => {
  for (const raw of [null, { schema_version: 2, players: props.players }]) {
    const out = selectAllPlayersToday(slate, roster, history, raw)
    expect(out.oddsGeneratedAt).toBeNull()
    expect(out.players.every(p => p.markets.pts.line === null)).toBe(true)
  }
  expect(selectAllPlayersToday(slate, null, history, props).players).toEqual([])
  expect(selectAllPlayersToday([], roster, history, props).players).toEqual([])
})
