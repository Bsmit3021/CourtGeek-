/** @jest-environment node */
import { readFileSync } from 'fs'
import { join } from 'path'

import { MATCHUP_OPPONENTS } from '@/lib/matchupOpponents'
import {
  currentSeason, fetchStandings, loadStandings, parseStandings, standingFor, standingsUrl,
  STANDINGS_STALE_AFTER_MS, viewStandings, type StandingsSnapshot,
} from '@/lib/standings'

const EAST = new Set(['ATL','BKN','BOS','CHA','CHI','CLE','DET','IND','MIA','MIL','NY','ORL','PHI','TOR','WSH'])
const NOW = new Date('2026-11-06T02:00:00Z')
const context = { season: 2027, fetchedAt: NOW.toISOString(), providerTimestamp: NOW.toISOString() }

/** Same shape as ESPN's response, listed worst-first as ESPN lists it. */
function feed(season = 2027, records: Record<string, [number, number]> = {}) {
  const group = (abbreviation: 'East' | 'West') => ({
    abbreviation,
    standings: {
      season, seasonType: 2,
      entries: MATCHUP_OPPONENTS.filter(t => EAST.has(t.abbreviation) === (abbreviation === 'East'))
        .map((t, i) => ({ t, seed: i + 1 })).reverse().map(({ t, seed }) => {
          const [wins, losses] = records[t.abbreviation] ?? [15 - seed, seed]
          return {
            team: { id: t.espnId, abbreviation: t.abbreviation },
            stats: [
              { name: 'wins', value: wins }, { name: 'losses', value: losses },
              { name: 'winPercent', value: wins / (wins + losses || 1) }, { name: 'playoffSeed', value: seed },
              { name: 'overall', summary: `${wins}-${losses}` },
            ],
          }
        }),
    },
  })
  return { season: { year: season, displayName: '2026-27' }, children: [group('East'), group('West')] }
}
const ok = (payload: unknown) => {
  const parsed = parseStandings(payload, context)
  if (parsed.status !== 'ok') throw new Error(parsed.detail)
  return parsed
}
const entries = (payload: ReturnType<typeof feed>, c = 0) => payload.children[c].standings.entries as any[]
const stat = (entry: any, name: string) => entry.stats.find((s: any) => s.name === name)
const expectRejected = (payload: unknown, reason: string) =>
  expect(parseStandings(payload, context)).toMatchObject({ status: 'rejected', reason })

describe('parseStandings', () => {
  test('accounts for all 30 franchises exactly once, with identity and conference', () => {
    const { teams } = ok(feed())
    expect(teams).toHaveLength(30)
    expect(new Set(teams.map(t => t.espnTeamId)).size).toBe(30)
    for (const opponent of MATCHUP_OPPONENTS) {
      expect(standingFor({ teams } as StandingsSnapshot, opponent.abbreviation)).toMatchObject({
        espnTeamId: opponent.espnId, name: opponent.name, conference: EAST.has(opponent.abbreviation) ? 'East' : 'West',
      })
    }
  })
  test('wins and losses come from the provider, and percentage is calculated', () => {
    const team = standingFor(ok(feed(2027, { PHX: [1, 5] })), 'PHX')!
    expect(team).toMatchObject({ wins: 1, losses: 5 })
    expect(team.winPct).toBeCloseTo(1 / 6)
  })
  test('0–0 is a real record with no percentage, not a zero percentage', () => {
    expect(standingFor(ok(feed(2027, { BOS: [0, 0] })), 'BOS')).toMatchObject({ wins: 0, losses: 0, winPct: null })
  })
  test('rank is the provider seed, not array position', () => {
    const east = ok(feed()).teams.filter(t => t.conference === 'East')
    expect(east.map(t => t.conferenceRank)).toEqual(Array.from({ length: 15 }, (_, i) => i + 1))
  })
  test('tied teams keep the provider tiebreak, including a worse record seeded above a better one', () => {
    const payload = feed(2027, { ATL: [4, 4], BKN: [4, 4], BOS: [6, 1], CHA: [7, 2] })
    const east = ok(payload).teams.filter(t => t.conference === 'East')
    expect(east.slice(0, 4).map(t => t.abbreviation)).toEqual(['ATL', 'BKN', 'BOS', 'CHA'])
  })
  test('duplicate or out-of-range seeds leave records but verify no rank', () => {
    const payload = feed()
    stat(entries(payload)[0], 'playoffSeed').value = 1
    const parsed = ok(payload)
    expect(parsed.teams.filter(t => t.conference === 'East').every(t => t.conferenceRank === null)).toBe(true)
    expect(parsed.teams.filter(t => t.conference === 'West').every(t => t.conferenceRank !== null)).toBe(true)
  })
  test('a game in progress changes nothing until the provider finalizes it', () => {
    const before = standingFor(ok(feed(2027, { PHX: [1, 5] })), 'PHX')
    const during = standingFor(ok(feed(2027, { PHX: [1, 5] })), 'PHX')
    const after = standingFor(ok(feed(2027, { PHX: [2, 5] })), 'PHX')
    expect(during).toEqual(before)
    expect(after).toMatchObject({ wins: 2, losses: 5 })
  })
  test('rejects a missing team', () => {
    const payload = feed(); entries(payload).pop()
    expectRejected(payload, 'invalid_response')
  })
  test('rejects a duplicate franchise', () => {
    const payload = feed(); entries(payload)[1] = entries(payload)[0]
    expectRejected(payload, 'invalid_response')
  })
  test('rejects an unmapped franchise and a mismatched identity', () => {
    const unknown = feed(); entries(unknown)[0].team.id = '99'
    expectRejected(unknown, 'invalid_response')
    const mismatch = feed(); entries(mismatch)[0].team.abbreviation = 'XXX'
    expectRejected(mismatch, 'invalid_response')
  })
  test('rejects a team in the wrong conference', () => {
    const payload = feed()
    const [a, b] = [entries(payload, 0)[0], entries(payload, 1)[0]]
    entries(payload, 0)[0] = b; entries(payload, 1)[0] = a
    expectRejected(payload, 'invalid_response')
  })
  test.each(['wins', 'losses'])('missing %s rejects rather than becoming zero', name => {
    const payload = feed()
    entries(payload)[0].stats = entries(payload)[0].stats.filter((s: any) => s.name !== name)
    expectRejected(payload, 'invalid_response')
  })
  test('rejects provider fields that disagree with each other', () => {
    const summary = feed(); stat(entries(summary)[0], 'overall').summary = '9-9'
    expectRejected(summary, 'invalid_response')
    const percent = feed(); stat(entries(percent)[0], 'winPercent').value = 0.99
    expectRejected(percent, 'invalid_response')
  })
  test('another season never passes, at the root or in a conference', () => {
    expectRejected(feed(2026), 'season_mismatch')
    const mixed = feed(); mixed.children[1].standings.season = 2026
    expectRejected(mixed, 'season_mismatch')
    const preseason = feed(); preseason.children[0].standings.seasonType = 1
    expectRejected(preseason, 'season_mismatch')
  })
  test('an empty success is distinct from a malformed one', () => {
    expectRejected({ season: { year: 2027 }, children: [] }, 'empty_response')
    const noEntries = feed()
    noEntries.children.forEach(c => { c.standings.entries = [] })
    expectRejected(noEntries, 'empty_response')
    expectRejected({ message: 'nope' }, 'invalid_response')
    expectRejected(null, 'invalid_response')
  })
})

describe('season resolution', () => {
  test.each([
    ['2026-11-06', 2027], ['2027-06-30', 2027], ['2027-07-01', 2028], ['2026-01-15', 2026],
  ])('%s is season %i, and the URL requests it', (date, season) => {
    expect(currentSeason(new Date(`${date}T12:00:00Z`))).toBe(season)
    expect(standingsUrl(season)).toContain(`season=${season}&seasontype=2`)
  })
})

describe('viewStandings', () => {
  const snapshot = ok(feed())
  const after = (ms: number) => new Date(NOW.getTime() + ms)
  test('current inside the window, stale past it, and the data stays', () => {
    expect(viewStandings(snapshot, after(STANDINGS_STALE_AFTER_MS)).freshness).toBe('current')
    expect(viewStandings(snapshot, after(STANDINGS_STALE_AFTER_MS + 1))).toEqual({ freshness: 'stale', snapshot })
  })
  test('age runs from the older timestamp', () => {
    const old = { ...snapshot, providerTimestamp: new Date(NOW.getTime() - STANDINGS_STALE_AFTER_MS - 1).toISOString() }
    expect(viewStandings(old, NOW).freshness).toBe('stale')
  })
  test('season rollover makes the old snapshot unavailable, not stale', () => {
    expect(viewStandings(snapshot, new Date('2027-07-01T00:00:00Z'))).toEqual({ freshness: 'unavailable', snapshot: null })
  })
  test('no snapshot is unavailable', () => {
    expect(viewStandings(null, NOW).freshness).toBe('unavailable')
  })
})

describe('network readers', () => {
  const realFetch = global.fetch
  afterEach(() => { global.fetch = realFetch })
  const respond = (body: unknown, init: ResponseInit = {}) => { global.fetch = jest.fn().mockResolvedValue(new Response(JSON.stringify(body), init)) as any }

  test('fetchStandings records the provider Date and requests the resolved season', async () => {
    respond(feed(), { headers: { date: 'Fri, 06 Nov 2026 01:59:00 GMT' } })
    const result = await fetchStandings(NOW)
    expect(result).toMatchObject({ status: 'ok', season: 2027, providerTimestamp: '2026-11-06T01:59:00.000Z', fetchedAt: NOW.toISOString() })
    expect((global.fetch as jest.Mock).mock.calls[0][0]).toBe(standingsUrl(2027))
    expect((global.fetch as jest.Mock).mock.calls[0][1]).toMatchObject({ cache: 'no-store' })
  })
  test('no Date header means no provider timestamp, not an invented one', async () => {
    respond(feed())
    expect(await fetchStandings(NOW)).toMatchObject({ status: 'ok', providerTimestamp: null })
  })
  test('provider unavailable is provider_failure, for an error status and a network error', async () => {
    respond({}, { status: 503 })
    expect(await fetchStandings(NOW)).toMatchObject({ status: 'rejected', reason: 'provider_failure' })
    global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
    expect(await fetchStandings(NOW)).toMatchObject({ status: 'rejected', reason: 'provider_failure' })
  })
  test('an empty success is not reported as a provider failure', async () => {
    respond({ season: { year: 2027 }, children: [] })
    expect(await fetchStandings(NOW)).toMatchObject({ status: 'rejected', reason: 'empty_response' })
  })
  test('loadStandings keeps the previous snapshot on failure or an unavailable answer', async () => {
    const previous = ok(feed())
    respond({}, { status: 500 })
    expect(await loadStandings(previous)).toBe(previous)
    respond({ status: 'unavailable', reason: 'provider_failure' })
    expect(await loadStandings(previous)).toBe(previous)
    global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
    expect(await loadStandings(previous)).toBe(previous)
    respond(previous)
    expect(await loadStandings(null)).toEqual(previous)
    expect((global.fetch as jest.Mock).mock.calls[0][1]).toMatchObject({ cache: 'no-cache' })
  })
})

describe('separation from projections', () => {
  const root = process.cwd()
  test('forecast artifacts and pipeline do not read this contract', () => {
    const projections = JSON.parse(readFileSync(join(root, 'backend/data/predictions/season_projections.json'), 'utf8'))
    expect(projections.teams[0]).toHaveProperty('p_playoffs')
    expect(projections.teams[0]).not.toHaveProperty('conferenceRank')
    expect(readFileSync(join(root, 'backend/scripts/forecast_season.py'), 'utf8')).not.toContain('api/v1/standings')
    expect(readFileSync(join(root, 'src/lib/artifacts.ts'), 'utf8')).not.toContain('standings')
  })
  test('every abbreviation the forecasts use resolves to a franchise here', () => {
    const forecasts = JSON.parse(readFileSync(join(root, 'backend/data/predictions/game_forecasts.json'), 'utf8'))
    const known = new Set(MATCHUP_OPPONENTS.map(t => t.abbreviation as string))
    for (const game of forecasts.games) {
      expect(known.has(game.home.abbreviation)).toBe(true)
      expect(known.has(game.away.abbreviation)).toBe(true)
    }
  })
})

/**
 * Games behind, the last ten and the streak are OPTIONAL, unlike W–L: a
 * missing one is null and the view prints a dash. What must not happen is a
 * wrong one getting through, or one of them taking the whole document down.
 */
describe('presentation stats', () => {
  const push = (entry: any, stat: Record<string, unknown>) => { entry.stats.push(stat); return entry }
  const one = (stats: Record<string, unknown>[]) => {
    const payload = feed()
    for (const s of stats) push(entries(payload)[0], s)
    // entries() lists worst-first, so index 0 is the 15th seed.
    return ok(payload).teams.filter(t => t.conference === 'East').at(-1)!
  }

  test('all three are read from the provider', () => {
    const team = one([
      { name: 'gamesBehind', value: 10.5 },
      { name: 'streak', value: -6, displayValue: 'L6' },
      { name: 'Last Ten Games', displayValue: '1-9' },
    ])
    expect(team).toMatchObject({ gamesBehind: 10.5, streak: -6, lastTen: { wins: 1, losses: 9 } })
  })
  test('absent stats are null, and the document still parses', () => {
    expect(one([])).toMatchObject({ gamesBehind: null, streak: null, lastTen: null, logo: null })
  })
  test('a streak whose text disagrees with its sign is refused, not guessed', () => {
    expect(one([{ name: 'streak', value: 3, displayValue: 'L3' }]).streak).toBeNull()
    expect(one([{ name: 'streak', value: 3, displayValue: 'W3' }]).streak).toBe(3)
  })
  test('a zero streak is no streak', () => {
    expect(one([{ name: 'streak', value: 0, displayValue: 'W0' }]).streak).toBeNull()
  })
  test('games behind is never negative, and halves are kept', () => {
    expect(one([{ name: 'gamesBehind', value: -1 }]).gamesBehind).toBeNull()
    expect(one([{ name: 'gamesBehind', value: 0 }]).gamesBehind).toBe(0)
    expect(one([{ name: 'gamesBehind', value: 9.5 }]).gamesBehind).toBe(9.5)
  })
  test('the last ten counts at most ten games and must be a W-L pair', () => {
    expect(one([{ name: 'Last Ten Games', displayValue: '8-2' }]).lastTen).toEqual({ wins: 8, losses: 2 })
    expect(one([{ name: 'Last Ten Games', displayValue: '3-0' }]).lastTen).toEqual({ wins: 3, losses: 0 })
    expect(one([{ name: 'Last Ten Games', displayValue: '9-9' }]).lastTen).toBeNull()
    expect(one([{ name: 'Last Ten Games', displayValue: 'W8' }]).lastTen).toBeNull()
  })
  test('only an espncdn default mark is taken as the logo', () => {
    const withLogos = (logos: unknown) => {
      const payload = feed()
      entries(payload)[0].team.logos = logos
      return ok(payload).teams.filter(t => t.conference === 'East').at(-1)!.logo
    }
    expect(withLogos([{ href: 'https://a.espncdn.com/i/teamlogos/nba/500/mil.png', rel: ['full', 'default'] }]))
      .toBe('https://a.espncdn.com/i/teamlogos/nba/500/mil.png')
    expect(withLogos([{ href: 'https://a.espncdn.com/i/teamlogos/nba/500-dark/scoreboard/mil.png', rel: ['full', 'scoreboard', 'dark'] }])).toBeNull()
    expect(withLogos([{ href: 'https://elsewhere.example/mil.png', rel: ['default'] }])).toBeNull()
    expect(withLogos('not a list')).toBeNull()
  })
})
