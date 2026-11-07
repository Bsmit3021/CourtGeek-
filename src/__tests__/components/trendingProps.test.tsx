import { render, screen } from '@testing-library/react'
import { TrendingProps } from '@/components/today/TrendingProps'
import type { PlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'
import type { RosterIndex } from '@/lib/courtgeekRosterIndex'
import { propResult } from '@/lib/propObservation'
import { MIN_BOOKS, MIN_SAMPLE, selectTrendingProps } from '@/lib/trendingProps'
import fixture from '../fixtures/player_props_bkn_atl.json'

// Recorded-response fixture (see its _fixture note): the publisher's own output
// for BKN @ ATL plus frozen ATL/BKN roster and history slices.
const fixtureProps = fixture.player_props as unknown as {
  games: Array<{ game_id: string; home: string; away: string; commence_time: string }>
  players: Record<string, Array<{ game_id: string; market: string; line: number }>>
}
const fixtureRoster: RosterIndex = { season: fixture.roster_index.season, retrievedAt: fixture.roster_index.retrieved_at,
  players: (fixture.roster_index.players as string[][]).map(([id, name, , team, position]) => ({ id, name, team, position })) }
const fixtureHistory = fixture.player_history as unknown as PlayerHistoryArtifact

const NOW = new Date('2026-11-07T12:00:00Z')
const team = (abbreviation: string) => ({ abbreviation })
const slate = [{ game_id: 'g1', home: team('ATL'), away: team('BKN') }]
const roster: RosterIndex = { season: 2027, retrievedAt: '2026-11-06T00:00:00Z', players: [
  ['1', 'ATL'], ['2', 'ATL'], ['3', 'BKN'], ['4', 'BKN'], ['5', 'ATL'], ['6', 'BOS'], ['7', 'ATL'], ['8', 'BKN'], ['9', 'ATL'],
].map(([id, t]) => ({ id, name: `Player ${id}`, team: t, position: 'G' })) }
const obs = (pts: number | null, reb = 5, ast = 3) => ({ pts, reb, ast, date_utc: '2026-11-01T00:00:00Z' })
const games = (pts: Array<number | null>) => ({ observations: pts.map((p) => obs(p)) })
const history = { players: {
  'espn:1': games([30, 30, 30, 30, 30, 30, 30, 30, 30, 10]), // 9/10 over 20.5
  'espn:2': games([25, 25, 25, 25, 25, 25, 25, 25, 10, 10]), // 8/10
  'espn:3': games([30, 30, 30, 30]),                          // too few games
  'espn:4': games([30, 30, 30, 30, 30, 30, 30, 30, 30, 30]), // only an alternate line
  'espn:5': games([21, 21, 21, 21, 21, 21, 21, 21, 21, 21]), // all pushes at 21
  'espn:6': games([30, 30, 30, 30, 30, 30, 30, 30, 30, 30]), // not on the slate's teams
  'espn:7': games([25, 25, 25, 25, 25, 25, 25, 25, 25, 25, 10, 10]), // L10 only: 8/10
  'espn:8': games([25, 25, 25, 25, 25, 25, 25, 10, 10, 10]), // 7/10
  'espn:9': games([25, 25, 25, 25, 25, 25, 10, 10, 10, 10]), // 6/10
} } as unknown as PlayerHistoryArtifact
const rows = (gameId: string, ...lines: number[]) => lines.map((line) => ({ game_id: gameId, market: 'player_points', line }))
const props = {
  schema_version: 1, generated_at: '2026-11-07T11:21:24Z',
  games: [{ game_id: 'g1', commence_time: '2026-11-08T00:40:00Z', home: 'ATL', away: 'BKN' },
          { game_id: 'other-day', commence_time: '2026-11-09T00:40:00Z', home: 'ATL', away: 'BKN' }],
  players: {
    '1': rows('g1', 20.5, 20.5, 15.5), '2': rows('g1', 20.5, 20.5, 20.5), '3': rows('g1', 20.5, 20.5),
    '4': rows('g1', 10.5), '5': rows('g1', 21, 21), '6': rows('g1', 20.5, 20.5), '7': rows('g1', 20.5, 20.5),
    '8': rows('g1', 20.5, 20.5), '9': [...rows('g1', 20.5, 20.5), ...rows('other-day', 5.5, 5.5, 5.5)],
  },
}

describe('trending ranking rule', () => {
  test('main lines only, enough history, slate teams only, ranked by hit rate then tie-breaks, top five', () => {
    const { entries, oddsGeneratedAt } = selectTrendingProps(slate, roster, history, props, NOW)
    expect(oddsGeneratedAt).toBe(props.generated_at)
    // 2 and 7 tie at 8/10 on 20.5; 2 has three books, 7 two.
    expect(entries.map((e) => e.athleteId)).toEqual(['1', '2', '7', '8', '9'])
    expect(entries[0]).toMatchObject({ line: 20.5, books: 2, hit: { over: 9, sample: 10 } })
    expect(entries.every((e) => e.books >= MIN_BOOKS && e.hit.sample >= MIN_SAMPLE)).toBe(true)
    // Player 9's other-day 5.5 line was never read.
    expect(entries.find((e) => e.athleteId === '9')).toMatchObject({ line: 20.5, hit: { over: 6 } })
  })
  test('one entry per player: the best market wins', () => {
    const withReb = { ...props, players: { ...props.players, '2': [...props.players['2'], { game_id: 'g1', market: 'player_rebounds', line: 4.5 }, { game_id: 'g1', market: 'player_rebounds', line: 4.5 }] } }
    const two = selectTrendingProps(slate, roster, history, withReb, NOW).entries.filter((e) => e.athleteId === '2')
    expect(two).toHaveLength(1)
    expect(two[0]).toMatchObject({ prop: 'reb', line: 4.5, hit: { over: 10, sample: 10 } })
  })
  test('pushes count in the sample, not as overs', () => {
    const solo = { ...props, players: { '5': props.players['5'] } }
    expect(selectTrendingProps(slate, roster, history, solo, NOW).entries[0]).toMatchObject({ hit: { over: 0, push: 10, sample: 10, rate: 0 } })
  })
  test('tipped-off games, other dates, missing files and empty slates give no entries', () => {
    expect(selectTrendingProps(slate, roster, history, props, new Date('2026-11-08T01:00:00Z')).entries).toEqual([])
    expect(selectTrendingProps([{ game_id: 'none', home: team('ATL'), away: team('BKN') }], roster, history, props, NOW)).toEqual({ entries: [], oddsGeneratedAt: null })
    expect(selectTrendingProps(slate, roster, history, null, NOW).entries).toEqual([])
    expect(selectTrendingProps([], roster, history, props, NOW).entries).toEqual([])
  })
})

test('recorded odds: every entry is a slate player on a main line with a real L10 count, in rule order', () => {
  const raw = fixtureProps, hist = fixtureHistory, idx = fixtureRoster
  const fixtureSlate = raw.games.map((g) => ({ game_id: g.game_id, home: team(g.home), away: team(g.away) }))
  const before = new Date(Math.min(...raw.games.map((g) => Date.parse(g.commence_time))) - 60_000)
  const { entries } = selectTrendingProps(fixtureSlate, idx, hist, raw, before)
  expect(entries.length).toBeGreaterThan(0)
  expect(entries.length).toBeLessThanOrEqual(5)
  expect(new Set(entries.map((e) => e.athleteId)).size).toBe(entries.length)
  for (let i = 1; i < entries.length; i += 1) {
    const [a, b] = [entries[i - 1], entries[i]]
    expect(a.hit.rate! > b.hit.rate! || (a.hit.rate === b.hit.rate && a.hit.sample >= b.hit.sample)).toBe(true)
  }
  for (const e of entries) {
    const game = raw.games.find((g) => g.game_id === e.gameId)!
    expect([game.home, game.away]).toContain(idx.players.find((p) => p.id === e.athleteId)!.team)
    const market = { pts: 'player_points', reb: 'player_rebounds', ast: 'player_assists' }[e.prop]
    const listed = raw.players[e.athleteId].filter((r) => r.game_id === e.gameId && r.market === market && r.line === e.line)
    expect(listed.length).toBe(e.books)
    expect(e.books).toBeGreaterThanOrEqual(MIN_BOOKS)
    expect(e.hit.sample).toBeGreaterThanOrEqual(MIN_SAMPLE)
    // The main line is the most-listed one for that market.
    const counts = raw.players[e.athleteId].filter((r) => r.game_id === e.gameId && r.market === market)
      .reduce((m, r) => m.set(r.line, (m.get(r.line) ?? 0) + 1), new Map<number, number>())
    expect(Math.max(...Array.from(counts.values()))).toBe(e.books)
    const observed = hist.players[`espn:${e.athleteId}`].observations.slice(-10).map((o) => o[e.prop])
    expect(e.hit.over).toBe(observed.filter((v) => v !== null && v > e.line).length)
    expect(e.hit.sample).toBe(observed.filter((v) => v !== null).length)
  }
})

test('a missing odds snapshot yields no entries and the empty state', () => {
  const slate = fixtureProps.games.map((g) => ({ game_id: g.game_id, home: team(g.home), away: team(g.away) }))
  const data = selectTrendingProps(slate, fixtureRoster, fixtureHistory, null, new Date('2026-11-07T12:00:00Z'))
  expect(data).toEqual({ entries: [], oddsGeneratedAt: null })
  render(<TrendingProps data={data} />)
  expect(screen.getByRole('status')).toHaveTextContent('No player on this slate')
})

test('the sidebar lists entries with X/n, links to Prop observations, and colours bars by result', () => {
  jest.useFakeTimers().setSystemTime(NOW)
  const data = selectTrendingProps(slate, roster, history, props, NOW)
  const view = render(<TrendingProps data={data} />)
  const first = view.container.querySelector('[data-trending-entry="1"]')!
  expect(first).toHaveAttribute('href', '/players/espn/1?from=g1#prop-observation')
  expect(first).toHaveTextContent('ATL · PTS 20.5 · 2 books')
  expect(first.querySelector('[data-trending-hit]')).toHaveTextContent('L10 9/10 over')
  expect(first.querySelectorAll('[data-result="over"]')).toHaveLength(9)
  expect(first.querySelectorAll('[data-result="under"]')).toHaveLength(1)
  expect(view.container.querySelectorAll('[data-trending-entry]')).toHaveLength(5)
  expect(view.container.textContent).not.toMatch(/confidence|projection|bet now|edge/i)
  expect(propResult(20.5, 20.5)).toBe('push')
  jest.useRealTimers()
})

test('stale lines are labelled, tipped-off games drop out, and an empty slate says so', () => {
  const data = selectTrendingProps(slate, roster, history, props, NOW)
  jest.useFakeTimers().setSystemTime(new Date('2026-11-07T18:00:00Z'))
  const view = render(<TrendingProps data={data} />)
  expect(view.container.querySelector('[data-trending-stamp]')).toHaveTextContent('Stale · Lines published')
  view.unmount()
  jest.setSystemTime(new Date('2026-11-08T02:00:00Z'))
  render(<TrendingProps data={data} />)
  expect(screen.getByRole('status')).toHaveTextContent('No player on this slate')
  jest.useRealTimers()
})
