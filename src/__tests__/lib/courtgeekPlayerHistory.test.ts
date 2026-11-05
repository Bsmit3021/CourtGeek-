/** Synthetic observations test boundaries; they are never published coverage. */
import {
  getPlayerHistory,
  playerHistoryFreshness,
  playerHistoryKey,
  playerHistoryView,
  playerHistoryWindow,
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

test('an unrecognised window falls back to the widest, never the narrowest', () => {
  expect(playerHistoryWindow('3')).toBe(3)
  expect(playerHistoryWindow('5')).toBe(5)
  expect(playerHistoryWindow(10)).toBe(10)
  expect(playerHistoryWindow(['3', '5'])).toBe(3)
  for (const bad of [undefined, null, '', '4', '0', '-5', '1e3', 'nonsense', {}, '10; drop table'])
    expect(playerHistoryWindow(bad)).toBe(10)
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
