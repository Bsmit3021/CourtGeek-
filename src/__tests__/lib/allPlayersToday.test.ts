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

// Synthetic, shaped like the published file (backend/scripts/build_player_props.py).
const book = (bookmaker: string, market: string, line: number, over: number, under: number, last_update: string, game_id = 'g1') =>
  ({ bookmaker, bookmaker_key: bookmaker.toLowerCase(), game_id, market, line, over, under, last_update })
const mins = (rows: Array<[number, number, number, number]>) => rows.map(([minutes, pts, reb, ast], i) =>
  ({ game_id: `m${i}`, date_utc: `2026-10-${String(10 + i).padStart(2, '0')}T00:00:00Z`, minutes, pts, reb, ast }))

test('one attributed price at the consensus line: the latest update, ties by bookmaker', () => {
  const file = { schema_version: 1, generated_at: '2026-11-10T23:00:00Z', games: [{ game_id: 'g1' }], players: { '1': [
    book('FanDuel', 'player_points', 20.5, -112, -108, '2026-11-10T22:00:00Z'),
    book('DraftKings', 'player_points', 20.5, -110, -110, '2026-11-10T22:30:00Z'),
    book('BetMGM', 'player_points', 21.5, +100, -120, '2026-11-10T22:59:00Z'),
    book('Caesars', 'player_rebounds', 5.5, -105, -115, '2026-11-10T22:10:00Z'),
    book('Bovada', 'player_rebounds', 5.5, -125, -105, '2026-11-10T22:10:00Z'),
  ] } }
  const [guard] = selectAllPlayersToday(slate, roster, history, file).players
  expect(guard.markets.pts).toMatchObject({ line: 20.5, books: 2, price: { bookmaker: 'DraftKings', over: -110, under: -110, lastUpdate: '2026-11-10T22:30:00Z' } })
  expect(guard.markets.reb.price).toMatchObject({ bookmaker: 'Bovada', over: -125 })
  expect(guard.markets.ast).toMatchObject({ line: null, price: null })
})

test('every rostered player of every slate team, ordered by recent role; idle teams never appear', () => {
  const twoGames = [...slate, { game_id: 'g2', date_utc: '2026-11-11T02:00:00Z', home: { abbreviation: 'DEN' }, away: { abbreviation: 'MIA' } }]
  const r = { ...roster, players: [
    { id: '10', name: 'Deep Bench', team: 'BOS', position: 'G' }, { id: '11', name: 'Star Scorer', team: 'DEN', position: 'F' },
    { id: '12', name: 'Busy Defender', team: 'MIA', position: 'F' }, { id: '13', name: 'New Signing', team: 'NYK', position: 'C' },
    { id: '14', name: 'Sixth Man', team: 'NYK', position: 'G' }, { id: '15', name: 'Off Tonight', team: 'LAL', position: 'G' },
  ] } as RosterIndex
  const h = { generated_at: '2026-11-10T09:00:00Z', players: {
    'espn:10': { completed_observations: 5, observations: mins([[6, 2, 1, 0], [8, 4, 1, 1]]) },
    'espn:11': { completed_observations: 9, observations: mins([[35, 30, 10, 8], [36, 28, 12, 9]]) },
    'espn:12': { completed_observations: 9, observations: mins([[38, 8, 6, 2], [37, 10, 5, 3]]) },
    'espn:14': { completed_observations: 9, observations: mins([[22, 18, 3, 4], [20, 16, 2, 3]]) },
  } } as unknown as PlayerHistoryArtifact
  const out = selectAllPlayersToday(twoGames, r, h, null)
  // 24+ minutes first (production decides inside a tier), then 12+, under 12, then no games yet.
  expect(out.players.map(p => p.name)).toEqual(['Star Scorer', 'Busy Defender', 'Sixth Man', 'Deep Bench', 'New Signing'])
  expect(new Set(out.players.map(p => p.team))).toEqual(new Set(['BOS', 'NYK', 'DEN', 'MIA']))
  expect(out.players[0].prominence).toMatchObject({ tier: 3, minutes: 35.5, production: 48.5, games: 2 })
  expect(out.players.at(-1)!.prominence).toMatchObject({ tier: 0, minutes: null, games: 0 })
  // Deterministic: the same inputs give the same order.
  expect(selectAllPlayersToday(twoGames, r, h, null).players.map(p => p.athleteId)).toEqual(out.players.map(p => p.athleteId))
})

test('each game says why it has no lines, from the file alone', () => {
  const three = [
    { game_id: 'early', date_utc: '2026-11-12T00:00:00Z', home: { abbreviation: 'IND' }, away: { abbreviation: 'WSH' } },
    { game_id: 'g1', date_utc: '2026-11-12T01:00:00Z', home: { abbreviation: 'BOS' }, away: { abbreviation: 'NYK' } },
    { game_id: 'late', date_utc: '2026-11-12T03:00:00Z', home: { abbreviation: 'POR' }, away: { abbreviation: 'OKC' } },
  ]
  const file = { schema_version: 1, generated_at: '2026-11-12T00:14:00Z', players: { '1': [book('DraftKings', 'player_points', 20.5, -110, -110, '2026-11-12T00:13:00Z')] } }
  expect(selectAllPlayersToday(three, roster, history, file).games.map(g => [g.gameId, g.lines]))
    .toEqual([['early', 'tipped_before_fetch'], ['g1', 'published'], ['late', 'not_posted']])
  expect(selectAllPlayersToday(three, roster, history, null).games.every(g => g.lines === 'no_file')).toBe(true)
})

test('at the 1:00 AM ET rollover the next day keeps only its own games and never borrows the previous day\'s lines', () => {
  const nextDay = [{ game_id: 'g9', date_utc: '2026-11-12T00:00:00Z', home: { abbreviation: 'LAL' }, away: { abbreviation: 'NYK' } }]
  const out = selectAllPlayersToday(nextDay, roster, history, props)
  expect(out.players.map(p => p.athleteId).sort()).toEqual(['2', '3'])
  expect(out.players.every(p => PROPS_KEYS.every(k => p.markets[k].line === null && p.markets[k].price === null))).toBe(true)
  expect(out.games[0].lines).toBe('not_posted')
  expect(out.oddsGeneratedAt).toBeNull()
})
const PROPS_KEYS = ['pts', 'reb', 'ast'] as const
