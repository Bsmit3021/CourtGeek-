/** Synthetic observations test boundaries; they are never published coverage. */
import {
  getPlayerHistory,
  getPlayerHistoryArtifact,
  PLAYER_HISTORY_MAX_WINDOW,
  PLAYER_HISTORY_WINDOWS,
  playerHistoryFreshness,
  playerHistoryKey,
  playerHistoryProblem,
  playerHistoryView,
  selectPlayerHistory,
  type PlayerHistory,
  type PlayerHistoryArtifact,
  type PlayerObservation,
} from '@/lib/courtgeekPlayerHistory'
import { ingestionHealth } from '@/lib/ingestion'

const identity = { provider: 'espn', id: '900000001' } as const

const observation = (day: number, extra: Partial<PlayerObservation> = {}): PlayerObservation => ({
  game_id: `g${day}`, date_utc: `2026-10-${String(day).padStart(2, '0')}T00:00:00+00:00`,
  season: 2027, season_type: 2, team_id: 1, team: 'Team One', team_abbreviation: 'ONE',
  opponent_team_id: 2, opponent: 'Team Two', opponent_abbreviation: 'TWO', home: true,
  starter: true, ejected: false, minutes: 30, pts: 10 + day, reb: 4, ast: 2,
  source: 'espn:summary', source_hash: `hash-${day}`, observed_at: '2026-10-28T00:00:00+00:00',
  ...extra,
})

const entry = (observations: PlayerObservation[], extra: Partial<PlayerHistory> = {}): PlayerHistory => ({
  identity: { provider: 'espn', athlete_id: identity.id, display_name: 'QA Guard', short_name: 'Q. Guard', guid: 'g-1' },
  window: 10, basis: 'observed', completed_observations: observations.length,
  dnp_games: 0, truncated: false, observations, ...extra,
})

const artifact = (players: Record<string, PlayerHistory>): PlayerHistoryArtifact => ({
  generated_at: '2026-10-28T00:00:00+00:00', schema_version: 6, basis: 'observed',
  window_max: 10, athletes: Object.keys(players).length,
  observations: Object.values(players).reduce((n, p) => n + p.observations.length, 0), players,
})

const twelve = Array.from({ length: 12 }, (_, i) => observation(i + 1))

test('each window takes the newest games and keeps them oldest first', () => {
  const file = artifact({ 'espn:900000001': entry(twelve) })
  for (const window of [3, 5, 10] as const) {
    const history = selectPlayerHistory(file, identity, window)!
    expect(history.observations).toHaveLength(window)
    expect(history.observations.at(-1)!.game_id).toBe('g12')
    expect(history.observations[0].game_id).toBe(`g${13 - window}`)
    expect(history.observations.map(o => o.date_utc)).toEqual([...history.observations.map(o => o.date_utc)].sort())
    expect(history.window).toBe(window)
    expect(history.truncated).toBe(true)
    expect(history.completed_observations).toBe(12)
  }
})

test('a history shorter than the window is served short, not padded or refused', () => {
  const history = selectPlayerHistory(artifact({ 'espn:900000001': entry([observation(1), observation(2), observation(3)]) }), identity, 10)!
  expect(history.observations).toHaveLength(3)
  expect(history.truncated).toBe(false)
  expect(history.completed_observations).toBe(3)
})

test('a DNP is absent from the window and reported as a count', () => {
  const history = selectPlayerHistory(artifact({
    'espn:900000001': entry([observation(1), observation(4)], { completed_observations: 2, dnp_games: 2 }),
  }), identity, 5)!
  expect(history.observations.map(o => o.game_id)).toEqual(['g1', 'g4'])
  expect(history.observations.every(o => o.pts !== 0)).toBe(true)
  expect(history.dnp_games).toBe(2)
  expect(history.truncated).toBe(false)
})

test('a missing statistic stays null and a published zero stays zero', () => {
  const history = selectPlayerHistory(artifact({
    'espn:900000001': entry([observation(1, { minutes: null, reb: null, ast: null }), observation(2, { pts: 0, reb: 0, ast: 0, minutes: 0 })]),
  }), identity, 5)!
  expect(history.observations[0]).toMatchObject({ pts: 11, minutes: null, reb: null, ast: null })
  expect(history.observations[1]).toMatchObject({ pts: 0, minutes: 0, reb: 0, ast: 0 })
})

test('an unobserved player, a missing artifact and an invalid id are all null', () => {
  const file = artifact({ 'espn:900000001': entry(twelve) })
  expect(selectPlayerHistory(file, { provider: 'espn', id: '404404404' }, 5)).toBeNull()
  // Equal numbers from different providers are different people.
  expect(selectPlayerHistory(file, { provider: 'nba', id: identity.id }, 5)).toBeNull()
  expect(selectPlayerHistory(file, { provider: 'espn', id: 'drop table' }, 5)).toBeNull()
  expect(selectPlayerHistory(null, identity, 5)).toBeNull()
  expect(playerHistoryKey({ provider: 'espn', id: '0' })).toBeNull()
  expect(playerHistoryKey(identity)).toBe('espn:900000001')
})

test('an observed player with no completed game is empty, not missing', () => {
  const history = selectPlayerHistory(artifact({ 'espn:900000001': entry([]) }), identity, 10)!
  expect(history).not.toBeNull()
  expect(history.observations).toEqual([])
  expect(history.truncated).toBe(false)
  expect(history.identity.display_name).toBe('QA Guard')
})

test('observations carry provenance and no prediction', () => {
  const [first] = selectPlayerHistory(artifact({ 'espn:900000001': entry([observation(1)]) }), identity, 3)!.observations
  expect(first).toMatchObject({ source: 'espn:summary', source_hash: 'hash-1', observed_at: '2026-10-28T00:00:00+00:00' })
  expect(Object.keys(first).filter(k => /^(p_|exp_|elo)/.test(k))).toEqual([])
})

test('the published artifact reads back, or reports that it has not been written', () => {
  // Reads the real file when the publisher has run. Either state is valid;
  // what must never happen is a shape that looks like a history and is not.
  const history = getPlayerHistory(identity, 5)
  expect(history === null || history.basis === 'observed').toBe(true)
})

test('the view tells the three absences apart', () => {
  const file = artifact({ 'espn:900000001': entry(twelve) })
  expect(playerHistoryView(file, identity, 5)).toMatchObject({ status: 'observed', window: 5 })
  expect(playerHistoryView(file, identity, 5).history!.observations).toHaveLength(5)
  expect(playerHistoryView(artifact({ 'espn:900000001': entry([]) }), identity, 5))
    .toMatchObject({ status: 'no_completed_appearances' })
  expect(playerHistoryView(file, { provider: 'espn', id: '404404404' }, 5))
    .toMatchObject({ status: 'athlete_unobserved', history: null })
  expect(playerHistoryView(null, identity, 5))
    .toMatchObject({ status: 'artifact_unavailable', artifact: null, history: null })
})

const twentyFour = Array.from({ length: 24 }, (_, i) => observation(i + 1))

test('the contract serves up to twenty appearances, newest kept, oldest first', () => {
  expect(PLAYER_HISTORY_WINDOWS).toEqual([3, 5, 10, 20])
  expect(PLAYER_HISTORY_MAX_WINDOW).toBe(20)
  const history = selectPlayerHistory(artifact({ 'espn:900000001': entry(twentyFour) }), identity, 20)!
  expect(history.observations.map(o => o.game_id)).toEqual(Array.from({ length: 20 }, (_, i) => `g${i + 5}`))
  expect(history).toMatchObject({ window: 20, truncated: true, completed_observations: 24 })
})

test('fewer than twenty appearances are served as they are, never padded', () => {
  for (const count of [0, 1, 19]) {
    const history = selectPlayerHistory(artifact({ 'espn:900000001': entry(twentyFour.slice(0, count)) }), identity, 20)!
    expect(history.observations).toHaveLength(count)
    expect(history.truncated).toBe(false)
  }
  // A file published before the contract widened still reads, at its own width.
  const narrow = selectPlayerHistory(artifact({ 'espn:900000001': entry(twentyFour.slice(-10), { completed_observations: 24 }) }), identity, 20)!
  expect(narrow.observations).toHaveLength(10)
  expect(narrow.truncated).toBe(true)
})

describe('artifact validation', () => {
  const sized = (rows: PlayerObservation[], max: number, extra: Partial<PlayerHistoryArtifact> = {}) =>
    ({ ...artifact({ 'espn:900000001': entry(rows) }), window_max: max, ...extra })

  test('accepts twenty rows at twenty, and an earlier ten-row publication', () => {
    expect(playerHistoryProblem(sized(twentyFour.slice(-20), 20))).toBeNull()
    expect(playerHistoryProblem(sized(twentyFour.slice(-10), 10))).toBeNull()
    expect(playerHistoryProblem(sized([], 20))).toBeNull()
    expect(playerHistoryProblem(sized([observation(1, { minutes: null, pts: 0 })], 20))).toBeNull()
  })

  const two = [observation(1), observation(2)]
  test.each<[string, unknown, RegExp]>([
    ['not an object', [], /not a player-history artifact/],
    ['a window wider than the contract', sized(two, 21), /outside the contract/],
    ['a zero window', sized([], 0), /outside the contract/],
    ['more rows than the window', sized(twentyFour.slice(-11), 10), /more observations/],
    ['a predicted basis', sized(two, 20, { basis: 'predicted' as 'observed' }), /basis/],
    ['a key that is not the identity', { ...sized(two, 20), players: { 'espn:2': entry(two) } }, /key does not match/],
    ['rows out of order', sized([observation(2), observation(1)], 20), /oldest first/],
    ['a repeated game', sized([observation(1), observation(1)], 20), /repeated game/],
    ['a statistic as text', sized([observation(1, { pts: '12' as unknown as number })], 20), /neither a number nor null/],
    ['a missing statistic field', sized([observation(1, { reb: undefined })], 20), /neither a number nor null/],
    ['two seasons', sized([observation(1, { season: 2026 }), observation(2)], 20), /more than one season/],
    ['fewer completed games than rows', { ...sized(two, 20), players: { 'espn:900000001': entry(two, { completed_observations: 1 }) } }, /counts disagree/],
    ['wrong totals', sized(two, 20, { observations: 3 }), /totals disagree/],
  ])('rejects %s', (_, value, problem) => {
    expect(playerHistoryProblem(value)).toMatch(problem)
  })

  test('the committed artifact keeps the contract', () => {
    const published = getPlayerHistoryArtifact()
    expect(published).not.toBeNull()
    expect(playerHistoryProblem(published)).toBeNull()
    expect(published!.window_max).toBeLessThanOrEqual(PLAYER_HISTORY_MAX_WINDOW)
  })
})

/* -------------------------------------------------------------- freshness */

describe('freshness', () => {
  // The record's latest game tipped off Oct 12 00:00 UTC; it was published
  // on Oct 28 and has not changed since, because nothing new was played.
  const record = artifact({ 'espn:900000001': entry(twelve) })
  const now = new Date('2026-11-05T12:00:00Z')
  // The site's existing ESPN-check status, fed through its real 36-hour rule.
  const checked = (last_success_at: string, status = 'ok') =>
    ingestionHealth({ source: 'espn', status, seasons: [2027], warehouse_updated: true,
      last_success_at, event_count: 0 }, now)
  const final = (game_id: string, tipoff_utc: string) => ({ game_id, tipoff_utc })
  const finals = [final('g11', '2026-10-11T00:00:00+00:00'), final('g12', '2026-10-12T00:00:00+00:00')]

  test('checked: the daily check succeeded and no tracked final is newer than the record', () => {
    const fresh = playerHistoryFreshness(record, { finals, ingestion: checked('2026-11-05T11:05:00Z') })
    expect(fresh).toEqual({
      status: 'checked', published_at: '2026-10-28T00:00:00+00:00',
      latest_game_at: '2026-10-12T00:00:00+00:00', checked_at: '2026-11-05T11:05:00Z',
    })
  })

  test('weeks without games do not make an old publication stale', () => {
    // generated_at is a week old and no game has been played since; the
    // daily check found nothing new (event_count 0) and is still fresh.
    expect(playerHistoryFreshness(record, { finals, ingestion: checked('2026-11-05T11:05:00Z') }).status)
      .toBe('checked')
  })

  /* False-fresh scenarios. In the daily run the warehouse's ESPN check and
   * `score_live` run BEFORE player ingestion, so a fresh check and a longer
   * live record can sit beside a player record that failed to refresh. */

  test('warehouse refreshed, then player ingestion failed: tracked finals make it behind', () => {
    const tonight = [...finals, final('g13', '2026-10-13T00:00:00+00:00')]
    const fresh = playerHistoryFreshness(record, { finals: tonight, ingestion: checked('2026-11-05T11:05:00Z') })
    expect(fresh).toMatchObject({ status: 'delayed', missing_games: 1 })
  })

  test('warehouse refreshed, then player ingestion failed on an untracked game: never claimed complete', () => {
    // The night's only game had no pre-tipoff forecast, so `finals` does not
    // list it. Nothing proves the record behind, and nothing proves it whole:
    // the state is `checked`, which the page words as a check, not a guarantee.
    const fresh = playerHistoryFreshness(record, { finals, ingestion: checked('2026-11-05T11:05:00Z') })
    expect(fresh.status).toBe('checked')
    expect(fresh.status).not.toBe('current')
  })

  test('a game missing from earlier in the record is not "behind" and not proof of completeness', () => {
    // g5 is final and tracked, but absent from the record (say a partial
    // historical ingest). It is older than the latest game, so no newer
    // evidence supports "behind"; the record is only `checked`.
    const gappy = artifact({ 'espn:900000001': entry(twelve.filter(o => o.game_id !== 'g5')) })
    const all = [final('g5', '2026-10-05T00:00:00+00:00'), ...finals]
    expect(playerHistoryFreshness(gappy, { finals: all, ingestion: checked('2026-11-05T11:05:00Z') }).status)
      .toBe('checked')
  })

  test('no status the logic can return claims the record up to date', () => {
    const cases = [
      { finals, ingestion: checked('2026-11-05T11:05:00Z') },
      { finals: [...finals, final('g13', '2026-10-13T00:00:00+00:00')], ingestion: checked('2026-11-05T11:05:00Z') },
      { finals, ingestion: checked('2026-11-03T11:05:00Z') },
      { finals: null, ingestion: checked('2026-11-05T11:05:00Z') },
    ]
    for (const evidence of cases)
      expect(['checked', 'delayed', 'stale', 'unconfirmed']).toContain(playerHistoryFreshness(record, evidence).status)
  })

  test('delayed: the site has finals newer than the record', () => {
    const later = [...finals, final('g13', '2026-10-13T00:00:00+00:00'), final('g14', '2026-10-14T02:30:00+00:00')]
    const fresh = playerHistoryFreshness(record, { finals: later, ingestion: checked('2026-11-05T11:05:00Z') })
    expect(fresh).toMatchObject({ status: 'delayed', missing_games: 2, latest_missing_at: '2026-10-14T02:30:00+00:00' })
  })

  test('delayed does not need the check to be fresh: a missing final is evidence enough', () => {
    const later = [...finals, final('g13', '2026-10-13T00:00:00+00:00')]
    expect(playerHistoryFreshness(record, { finals: later, ingestion: checked('2026-11-05T11:05:00Z', 'unavailable') }).status)
      .toBe('delayed')
  })

  test('stale: the daily check itself stopped succeeding under the existing rule', () => {
    const fresh = playerHistoryFreshness(record, { finals, ingestion: checked('2026-11-03T11:05:00Z') })
    expect(fresh).toMatchObject({ status: 'stale', checked_at: '2026-11-03T11:05:00Z' })
  })

  test.each([
    ['no published finals to compare', null, checked('2026-11-05T11:05:00Z')],
    ['the last check failed', finals, checked('2026-11-05T11:05:00Z', 'unavailable')],
    ['no ingestion status at all', finals, ingestionHealth(null, now)],
  ])('unconfirmed when %s: the publication time is all that is known', (_, evidence, ingestion) => {
    const fresh = playerHistoryFreshness(record, { finals: evidence, ingestion })
    expect(fresh.status).toBe('unconfirmed')
    expect(fresh.published_at).toBe('2026-10-28T00:00:00+00:00')
  })

  test('the latest game is taken across every athlete, not one window', () => {
    const other = { ...entry([observation(20)]), identity: { ...entry([]).identity, athlete_id: '2' } }
    const both = artifact({ 'espn:900000001': entry(twelve), 'espn:2': other })
    expect(playerHistoryFreshness(both, { finals, ingestion: checked('2026-11-05T11:05:00Z') }).latest_game_at)
      .toBe('2026-10-20T00:00:00+00:00')
  })
})
