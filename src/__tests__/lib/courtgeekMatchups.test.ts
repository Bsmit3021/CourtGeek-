/** @jest-environment node */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import {
  MATCHUP_OPPONENTS,
  OPPONENT_ALIASES,
  getMatchupView,
  opponentByAbbreviation,
  selectMatchup,
  selectOpponent,
} from '@/lib/courtgeekMatchups'

const BOS = opponentByAbbreviation('BOS')!
const identity = { provider: 'espn', id: '100' } as const
const FIELDS = ['game_id', 'date_utc', 'season', 'season_type', 'team_espn_id', 'minutes', 'pts', 'reb', 'ast', 'source_hash']
const row = (game: string, date: string, over: Partial<Record<'season' | 'team' | 'min' | 'pts' | 'reb' | 'ast', unknown>> = {}) =>
  [game, date, over.season ?? 2026, 2, over.team ?? '23', 'min' in over ? over.min : 30, 'pts' in over ? over.pts : 10, 'reb' in over ? over.reb : 5, 'ast' in over ? over.ast : 3, `h-${game}`]
const artifact = (players: Record<string, unknown>, coverage: Record<string, unknown> = {}) => ({
  schema_version: 1, basis: 'observed', source: 'espn', generated_at: '2026-11-05T00:00:00+00:00',
  opponent: { espn_id: '2', name: 'Boston Celtics', abbreviation: 'BOS' },
  seasons: [2025, 2026, 2027], current_season: 2027, observation_fields: FIELDS,
  coverage: { seasons: { 2027: { in_progress: true, season_types: {} } }, unavailable_games: [], identity_omissions: [], pending_games: [], ...coverage },
  players,
})
const observed = (rows: unknown[], meetings = rows.length, players = {}) =>
  selectMatchup(artifact({ 'espn:100': { name: 'P', meetings, observations: rows }, ...players }), identity, BOS)

describe('identity and decoding', () => {
  test('maps the route identity to espn:<athlete_id> and keeps players apart', () => {
    const view = observed([row('g1', '2026-01-01', { pts: 30 })], 1, { 'espn:200': { name: 'Q', meetings: 1, observations: [row('g9', '2026-02-01', { pts: 7 })] } })
    expect(view.status === 'observed' && view.observations.map(o => [o.game_id, o.pts])).toEqual([['g1', 30]])
    expect(selectMatchup(artifact({}), { provider: 'nba', id: '100' }, BOS).status).toBe('artifact_unavailable')
  })

  test('decodes through the declared header, not a fixed position', () => {
    const raw = artifact({ 'espn:100': { name: 'P', meetings: 1, observations: [[...row('g1', '2026-01-01', { pts: 12, reb: 4 })].reverse()] } })
    raw.observation_fields = [...FIELDS].reverse()
    const view = selectMatchup(raw, identity, BOS)
    expect(view.status === 'observed' && [view.observations[0].pts, view.observations[0].reb]).toEqual([12, 4])
  })

  test('preserves order, statistics, nulls, zeros, trades and seasons', () => {
    const view = observed([
      row('g3', '2026-03-01', { min: null, pts: 12, reb: null }),
      row('g2', '2025-03-01', { season: 2025, min: 2, pts: 0, reb: 0, ast: 0 }),
      row('g1', '2024-12-01', { season: 2025, team: '4' }),
    ], 5)
    if (view.status !== 'observed') throw new Error(view.status)
    expect(view.meetings).toBe(5)
    expect(view.observations.map(o => o.game_id)).toEqual(['g3', 'g2', 'g1'])
    expect(view.observations[0]).toMatchObject({ minutes: null, pts: 12, reb: null, ast: 3 })
    expect(view.observations[1]).toMatchObject({ minutes: 2, pts: 0, reb: 0, ast: 0 })
    expect(view.observations.map(o => o.team_espn_id)).toEqual(['23', '23', '4'])
    expect(view.observations.map(o => o.season)).toEqual([2026, 2025, 2025])
  })

  test('an absent player is no recorded meeting, with coverage disclosed', () => {
    const view = selectMatchup(artifact({}, { unavailable_games: [{}], identity_omissions: [{}, {}], pending_games: [{}] }), identity, BOS)
    if (view.status !== 'no_recorded_meetings') throw new Error(view.status)
    expect(view.coverage).toMatchObject({ unavailableGames: 1, identityOmissions: 2, pendingGames: 1, currentSeasonInProgress: true })
  })
})

describe('bad artifacts', () => {
  test.each([
    ['null', null],
    ['wrong schema', { ...artifact({}), schema_version: 2 }],
    ['wrong basis', { ...artifact({}), basis: 'predicted' }],
    ['another opponent', { ...artifact({}), opponent: { espn_id: '13', abbreviation: 'LAL' } }],
    ['missing field', { ...artifact({}), observation_fields: FIELDS.slice(1) }],
    ['no coverage', { ...artifact({}), coverage: undefined }],
  ])('%s is unavailable', (_, raw) => {
    expect(selectMatchup(raw, identity, BOS).status).toBe('artifact_unavailable')
  })

  test.each([
    ['string statistic', [row('g', '2026-01-01', { pts: '10' })], 1],
    ['short row', [['g']], 1],
    ['more than three', [1, 2, 3, 4].map(i => row(`g${i}`, '2026-01-01')), 4],
    ['meetings below rows', [row('a', '2026-01-01'), row('b', '2026-01-02')], 1],
  ])('%s is unavailable', (_, rows, meetings) => {
    expect(observed(rows, meetings).status).toBe('artifact_unavailable')
  })

  test('missing and unparseable files are unavailable rather than thrown', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'matchups-'))
    expect(getMatchupView(identity, BOS, dir).status).toBe('artifact_unavailable')
    fs.writeFileSync(path.join(dir, '2.json'), '{oops')
    expect(getMatchupView(identity, BOS, dir).status).toBe('artifact_unavailable')
  })
})

describe('opponent selection', () => {
  const game = (date: string, home: string, away: string) => ({ date_utc: date, home: { abbreviation: home }, away: { abbreviation: away } })
  const now = new Date('2026-11-05T12:00:00Z')
  const latest = { team_abbreviation: 'NY', opponent_abbreviation: 'MIA' }
  const schedule = [game('2026-11-09T00:00:00Z', 'NY', 'LAL'), game('2026-11-07T00:00:00Z', 'DEN', 'NY'), game('2026-11-01T00:00:00Z', 'NY', 'CHI'), game('2026-11-06T00:00:00Z', 'BOS', 'ATL')]

  test('an explicit known abbreviation wins', () => {
    expect(selectOpponent('LAL', { latest, schedule, now })).toMatchObject({ basis: 'requested', rejected: null, opponent: { abbreviation: 'LAL' } })
    expect(selectOpponent('bos', { latest, schedule, now }).opponent.abbreviation).toBe('BOS')
  })
  test('defaults to the earliest future game of the latest team', () => {
    expect(selectOpponent(undefined, { latest, schedule, now })).toMatchObject({ basis: 'next_scheduled', team: 'NY', opponent: { abbreviation: 'DEN' } })
  })
  test('falls back to the latest opponent, then a labeled initial selection', () => {
    expect(selectOpponent(undefined, { latest, schedule: null, now })).toMatchObject({ basis: 'recent_opponent', opponent: { abbreviation: 'MIA' } })
    expect(selectOpponent(undefined, { latest: null, schedule, now })).toMatchObject({ basis: 'initial', opponent: { abbreviation: 'ATL' } })
  })
  test('an invalid abbreviation is rejected and disclosed', () => {
    expect(selectOpponent('XXX', { latest, schedule, now })).toMatchObject({ basis: 'next_scheduled', rejected: 'XXX' })
    expect(opponentByAbbreviation('STARS')).toBeNull()
  })
})

describe('committed artifacts', () => {
  const dir = path.join(process.cwd(), 'backend/data/courtgeek/player_matchups')
  test('the table covers all 30 and each real file reads as valid', () => {
    expect(MATCHUP_OPPONENTS).toHaveLength(30)
    expect(fs.readdirSync(dir)).toHaveLength(30)
    for (const team of MATCHUP_OPPONENTS) {
      const raw = JSON.parse(fs.readFileSync(path.join(dir, `${team.espnId}.json`), 'utf8'))
      expect(raw.opponent).toEqual({ espn_id: team.espnId, name: team.name, abbreviation: team.abbreviation })
      expect(getMatchupView(identity, team, dir).status).not.toBe('artifact_unavailable')
    }
  })
  test('a recorded DNP is not a played meeting', () => {
    const view = getMatchupView({ provider: 'espn', id: '5211983' }, BOS, dir)
    expect(view.status === 'observed' && view.observations.map(o => o.game_id)).not.toContain('401811023')
  })
})

// The matchup feature must not invent a player route of its own. The consumer
// directory at /players arrived with the six-page navigation (Stage 1) and the
// comparison page with player comparison, so the list is pinned to exactly those
// three: another entry means something added a route sideways.
test('the feature adds no player route', () => {
  const root = path.join(process.cwd(), 'src/app/(app)/players')
  const walk = (d: string): string[] => fs.readdirSync(d, { withFileTypes: true }).flatMap(e => e.isDirectory() ? walk(path.join(d, e.name)) : [path.relative(root, path.join(d, e.name))])
  expect(walk(root).filter(f => f.endsWith('page.tsx')).sort()).toEqual(['[provider]/[id]/page.tsx', 'compare/page.tsx', 'page.tsx'])
})

describe('abbreviation aliases', () => {
  test.each([['NYK', 'NY'], ['NY', 'NY'], ['GSW', 'GS'], ['GS', 'GS'], ['SAS', 'SA'], ['SA', 'SA'], ['NOP', 'NO'], ['NO', 'NO'], ['UTA', 'UTAH'], ['UTAH', 'UTAH'], ['WAS', 'WSH'], ['WSH', 'WSH'], ['nyk', 'NY'], ['gsw', 'GS']])('%s is %s', (code, canonical) => {
    expect(opponentByAbbreviation(code)?.abbreviation).toBe(canonical)
  })
  test('each code names one franchise, and no alias shadows a real code', () => {
    const codes = MATCHUP_OPPONENTS.map(t => t.abbreviation as string)
    expect(new Set(codes).size).toBe(30)
    expect(new Set(MATCHUP_OPPONENTS.map(t => t.espnId)).size).toBe(30)
    for (const team of MATCHUP_OPPONENTS) expect(opponentByAbbreviation(team.abbreviation)).toBe(team)
    expect(Object.keys(OPPONENT_ALIASES).filter(a => codes.includes(a))).toEqual([])
  })
  test.each(['XXX', '', 'constructor', '__proto__', 'toString', 42, null, undefined])('%s is rejected safely', code => {
    expect(opponentByAbbreviation(code)).toBeNull()
  })
  test('an alias in ?vs= is an explicit selection of the canonical team', () => {
    expect(selectOpponent('NYK', { latest: null, schedule: null, now: new Date() })).toMatchObject({ basis: 'requested', rejected: null, opponent: { abbreviation: 'NY' } })
  })
  test('no reliable schedule never yields a next-scheduled basis', () => {
    const none = { team_abbreviation: 'NY', opponent_abbreviation: null }
    expect(selectOpponent(undefined, { latest: none, schedule: [], now: new Date() }).basis).toBe('initial')
  })
})
