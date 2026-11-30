/** Synthetic players and games test boundaries; they are never published. */
import type { GameForecast } from '@/lib/artifacts'
import type { PublicResult } from '@/lib/betaForecastSchema'
import { compareHref, readSelection } from '@/lib/compareParams'
import { getPlayerHistoryArtifact, type PlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'
import { getRosterIndex, type RosterIndex } from '@/lib/courtgeekRosterIndex'
import { directoryBeyondSlate, playerCatalog } from '@/lib/playerCatalog'
import { comparedPlayer, nextScheduledGame, samplesDiffer } from '@/lib/playerComparison'
import { directoryForms, sortPlayers } from '@/lib/playerDirectory'
import { analyzeHistory } from '@/lib/playerTrends'
import { searchPlayerCatalog } from '@/lib/todaySearch'

const NOW = new Date('2026-11-29T12:00:00Z')
const observations = (count: number, pts: (i: number) => number | null, minutes = 30) =>
  Array.from({ length: count }, (_, i) => ({
    game_id: `g${i}`, date_utc: `2026-11-${String(i + 1).padStart(2, '0')}T00:00:00Z`, team_abbreviation: 'NY',
    opponent_abbreviation: 'BOS', home: i % 2 === 0, minutes, pts: pts(i), reb: 0, ast: 2,
  }))
const entry = (id: string, name: string, rows: unknown[], completed = rows.length) => ({
  identity: { provider: 'espn', athlete_id: id, display_name: name, short_name: null, guid: null },
  completed_observations: completed, dnp_games: 1, observations: rows,
})
const history = { window_max: 20, players: {
  'espn:1': entry('1', 'Ann Long', observations(20, (i) => i), 23),
  'espn:2': entry('2', 'Bo Short', observations(8, (i) => (i === 3 ? null : 10), 40)),
  'espn:9': entry('9', 'Cy Departed', observations(12, () => 4, 12)), // 12 minutes a game
} } as unknown as PlayerHistoryArtifact
const roster: RosterIndex = { season: 2027, retrievedAt: '2026-11-28T00:00:00Z', players: [
  { id: '1', name: 'Ann Long', team: 'NY', position: 'G' },
  { id: '2', name: 'Bo Short', team: 'BOS', position: 'F' },
  { id: '3', name: 'Di Unused', team: 'LAL', position: null },
] }
const side = (abbreviation: string) => ({ abbreviation, name: abbreviation, logo: null })
const game = (id: string, date: string, home: string, away: string) =>
  ({ game_id: id, date_utc: date, home: side(home), away: side(away) }) as unknown as GameForecast
const schedule = [game('old', '2026-11-20T00:00:00Z', 'NY', 'BOS'), game('later', '2026-12-05T00:00:00Z', 'NY', 'LAL'),
  game('next', '2026-11-30T00:00:00Z', 'BOS', 'NY')]
const unpublished: PublicResult = { status: 'unavailable', reason: 'none' }
const catalog = playerCatalog(history, roster, NOW)
const build = (id: string, forecast: PublicResult = unpublished) =>
  comparedPlayer(catalog.find((p) => p.id === id)!, { history, schedule, forecast, now: NOW })

describe('catalog', () => {
  test('is every athlete in either publication, once, by canonical id', () => {
    expect(catalog.map((p) => [p.id, p.currentTeam ?? null, p.lastTeam])).toEqual([
      ['1', 'NY', 'NY'], ['2', 'BOS', 'NY'], ['9', null, 'NY'], ['3', 'LAL', null],
    ])
  })
  test('another season\'s roster says nothing about current teams', () => {
    const old = playerCatalog(history, { ...roster, season: 2026 }, NOW)
    expect(old).toHaveLength(4)
    expect(old.every((p) => p.currentTeam === null && p.position === null)).toBe(true)
  })
  test('the published artifacts give one row per id across roster and history', () => {
    const real = playerCatalog(getPlayerHistoryArtifact(), getRosterIndex(), new Date())
    const ids = new Set([...getRosterIndex()!.players.map((p) => p.id),
      ...Object.values(getPlayerHistoryArtifact()!.players).map((p) => p.identity.athlete_id)])
    expect(real).toHaveLength(ids.size)
    expect(new Set(real.map((p) => p.id))).toEqual(ids)
  })
  test('off-slate players merge into one recent-role order', () => {
    const slate = [{ athleteId: '2', name: 'Bo Short', prominence: { tier: 2, minutes: 40, production: 12, games: 8 } }] as never
    const { offSlate, roleRank } = directoryBeyondSlate(catalog, slate, history)
    expect(offSlate.map((p) => p.athleteId)).toEqual(['1', '9', '3'])
    const forms = directoryForms(offSlate, history)
    const merged = sortPlayers([{ athleteId: '3', name: 'Di Unused' }, ...offSlate.slice(0, 2), { athleteId: '2', name: 'Bo Short' }],
      forms, { key: 'role', descending: true }, roleRank)
    // 24+ minutes, then the 12+ tier by production, then no games.
    expect(merged.map((p) => p.athleteId)).toEqual(['1', '2', '9', '3'])
  })
  test('search matches names and returns players only', () => {
    expect(searchPlayerCatalog('long', catalog).map((p) => p.id)).toEqual(['1'])
    expect(searchPlayerCatalog('  ', catalog)).toEqual([])
    expect(searchPlayerCatalog('zzz', catalog)).toEqual([])
  })
})

describe('selection URL', () => {
  const known = new Set(['1', '2'])
  test('round-trips canonical identities', () => {
    expect(compareHref({ a: null, b: null })).toBe('/players/compare')
    expect(compareHref({ a: '1', b: '2' })).toBe('/players/compare?a=espn:1&b=espn:2')
    expect(compareHref({ a: null, b: '2' })).toBe('/players/compare?b=espn:2')
    expect(readSelection({ a: 'espn:2', b: 'espn:1' }, known)).toEqual({ selection: { a: '2', b: '1' }, problems: [] })
  })
  test('refuses the same player twice', () => {
    expect(readSelection({ a: 'espn:1', b: 'espn:1' }, known)).toEqual({ selection: { a: '1', b: null }, problems: ['duplicate'] })
  })
  test.each(['1', 'nba:1', 'espn:404', 'espn:01', 'espn:1x'])('refuses %s and keeps the other side', (bad) => {
    expect(readSelection({ a: bad, b: 'espn:2' }, known)).toEqual({ selection: { a: null, b: '2' }, problems: ['unknown_a'] })
  })
  test('takes the first of a repeated parameter and ignores an empty one', () => {
    expect(readSelection({ a: ['espn:1', 'espn:2'], b: '' }, known)).toEqual({ selection: { a: '1', b: null }, problems: [] })
  })
})

describe('compared players', () => {
  test('each keeps its own sample, with the shared definitions', () => {
    const ann = build('1'), bo = build('2')
    expect([ann.games.length, ann.completed, bo.games.length]).toEqual([20, 23, 8])
    expect(ann.form.pts).toEqual({ average: 9.5, sample: 20 })
    // A missing value leaves that average's sample; a recorded zero stays.
    expect(bo.form.pts).toEqual({ average: 10, sample: 7 })
    expect(bo.form.reb).toEqual({ average: 0, sample: 8 })
    expect(bo.games[3].pts).toBeNull()
    expect(ann.trends).toEqual(analyzeHistory(history.players['espn:1'].observations))
    expect(ann.trends.pts).toMatchObject({ status: 'improving', window: 10 })
    expect(bo.trends.pts).toMatchObject({ status: 'insufficient', reason: 'too_few_games' })
    expect(samplesDiffer(ann, bo)).toBe(true)
    expect(samplesDiffer(ann, ann)).toBe(false)
  })
  test('a rostered player without games is supported and stays empty', () => {
    const di = build('3')
    expect(di.games).toEqual([])
    expect(di.form.pts).toEqual({ average: null, sample: 0 })
    expect(di.projection).toEqual({ status: 'unavailable', reason: 'not_published' })
  })
  test('the next game is the current team\'s earliest one still ahead', () => {
    expect(build('1').nextGame).toEqual({ gameId: 'next', dateUtc: '2026-11-30T00:00:00Z', opponent: 'BOS', home: false })
    expect(build('3').nextGame).toMatchObject({ gameId: 'later', opponent: 'NY', home: false })
    // No current team listing means no schedule is guessed from an old team.
    expect(build('9').nextGame).toBeNull()
    expect(nextScheduledGame(schedule, 'MIA', NOW)).toBeNull()
  })
})
