import { fireEvent, render, screen, within } from '@testing-library/react'
import openingSlate from '@/components/schedule/__tests__/fixtures/opening-slate.json'
import { CompactGameCard } from '@/components/forecast/CompactGameCard'
import type { GameForecast } from '@/lib/artifacts'
import type { PlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'
import type { RosterIndex } from '@/lib/courtgeekRosterIndex'
import { keyPlayersFor, mostListedLine, selectKeyPlayer, type KeyPlayers } from '@/lib/keyPlayers'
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

const obs = (pts: number | null) => ({ pts, reb: 1, ast: 1 }) as never
const roster: RosterIndex = { season: 2027, retrievedAt: '2026-11-06T00:00:00Z', players: [
  { id: '1', name: 'High No Line', team: 'ATL', position: 'G' },
  { id: '2', name: 'Lined Scorer', team: 'ATL', position: 'F' },
  { id: '3', name: 'Lined Tie', team: 'ATL', position: 'C' },
  { id: '4', name: 'Short History', team: 'BKN', position: 'G' },
  { id: '5', name: 'Never Played', team: 'BKN', position: 'G' },
] }
const history = { players: {
  'espn:1': { observations: [40, 40, 40].map(obs) },
  'espn:2': { observations: [50, 10, 20, null, 30, 20].map(obs) },
  'espn:3': { observations: [15, 15, 15, 15].map(obs) },
  'espn:4': { observations: [12].map(obs) },
  'espn:5': { observations: [] },
} } as unknown as PlayerHistoryArtifact
const line = (line: number) => ({ game_id: 'g1', market: 'player_points', line })
const props = { schema_version: 1, generated_at: '2026-11-07T11:21:24Z', players: {
  '2': [line(19.5), line(20.5), line(19.5), { game_id: 'g1', market: 'player_assists', line: 3.5 }, { game_id: 'other', market: 'player_points', line: 40 }],
  '3': [line(18.5), line(18.5), line(18.5)],
} }

describe('key-player rule', () => {
  test('the most-listed line wins; ties go to the lower line', () => {
    expect(mostListedLine([19.5, 20.5, 19.5])).toEqual({ line: 19.5, books: 2 })
    expect(mostListedLine([21.5, 20.5])).toEqual({ line: 20.5, books: 1 })
    expect(mostListedLine([])).toBeNull()
  })
  test('a player with a line for this game outranks a higher scorer without one; L5 uses the last five games', () => {
    const pick = selectKeyPlayer('ATL', 'g1', roster, history, props)!
    // espn:2 last five are 10, 20, null, 30, 20 -> mean 20 over 4 published games.
    expect(pick).toMatchObject({ athleteId: '2', line: 19.5, books: 2, l5Average: 20, l5Sample: 4 })
    expect(pick.l5Hit).toMatchObject({ over: 3, under: 1, push: 0, sample: 4, missing: 1 })
  })
  test('equal L5 averages go to the line more bookmakers list, then the lower id', () => {
    const tied = { players: { ...history.players, 'espn:3': { observations: [20, 20, 20, 20].map(obs) } } } as unknown as PlayerHistoryArtifact
    expect(selectKeyPlayer('ATL', 'g1', roster, tied, props)!.athleteId).toBe('3')
    const sameBooks = { ...props, players: { ...props.players, '3': [line(18.5), line(18.5)] } }
    expect(selectKeyPlayer('ATL', 'g1', roster, tied, sameBooks)!.athleteId).toBe('2')
  })
  test('without any line the highest L5 scorer is shown with no line or hit rate; no history means no player', () => {
    const pick = selectKeyPlayer('BKN', 'g1', roster, history, props)!
    expect(pick).toMatchObject({ athleteId: '4', line: null, l5Sample: 1, l5Hit: null })
    expect(selectKeyPlayer('ATL', 'g1', roster, history, null)).toMatchObject({ athleteId: '1', line: null })
    expect(selectKeyPlayer('BOS', 'g1', roster, history, props)).toBeNull()
    expect(selectKeyPlayer('ATL', 'g1', null, history, props)).toBeNull()
  })
})

test('recorded odds: every key player is on that team, every line is an actual published points line', () => {
  const rosterIndex = fixtureRoster, hist = fixtureHistory, raw = fixtureProps
  expect(raw.games).toHaveLength(1)
  for (const game of raw.games) {
    const picks = keyPlayersFor({ game_id: game.game_id, home: { abbreviation: game.home }, away: { abbreviation: game.away } }, rosterIndex, hist, raw)
    // Both teams have priced players in the recording, so both picks exist and carry a line.
    expect(picks.home?.line).not.toBeNull()
    expect(picks.away?.line).not.toBeNull()
    expect(picks.oddsGeneratedAt).toBe(fixture.player_props.generated_at)
    for (const [side, pick] of [['home', picks.home], ['away', picks.away]] as const) {
      if (!pick) throw new Error(`no ${side} pick`)
      expect(rosterIndex.players.find((p) => p.id === pick.athleteId)?.team).toBe(game[side])
      const points = (raw.players[pick.athleteId] ?? []).filter((r) => r.game_id === game.game_id && r.market === 'player_points').map((r) => r.line)
      if (pick.line !== null) expect(points).toContain(pick.line)
      const published = hist.players[`espn:${pick.athleteId}`].observations.slice(-5).map((o) => o.pts).filter((v) => v !== null)
      expect(pick.l5Sample).toBe(published.length)
    }
  }
})

test('a missing odds snapshot still picks from history and shows no line, never a fabricated one', () => {
  const game = fixtureProps.games[0]
  const picks = keyPlayersFor({ game_id: game.game_id, home: { abbreviation: game.home }, away: { abbreviation: game.away } }, fixtureRoster, fixtureHistory, null)
  expect(picks.oddsGeneratedAt).toBeNull()
  for (const pick of [picks.home, picks.away]) expect(pick).toMatchObject({ line: null, books: 0, l5Hit: null })
  expect(keyPlayersFor({ game_id: 'x', home: { abbreviation: 'ATL' }, away: { abbreviation: 'BKN' } }, null, null, null)).toEqual({ home: null, away: null, oddsGeneratedAt: null })
})

const game = openingSlate[0] as GameForecast
const data: KeyPlayers = {
  oddsGeneratedAt: '2026-11-07T11:21:24Z',
  away: { athleteId: '2', name: 'Lined Scorer', team: game.away.abbreviation, category: 'PTS', line: 19.5, books: 2, l5Average: 20, l5Sample: 4,
    l5Hit: { over: 3, under: 1, push: 0, sample: 4, missing: 1, rate: 0.75 } },
  home: null,
}

test('the chevron expands and collapses two columns, away left and home right, without touching the game links', () => {
  jest.useFakeTimers().setSystemTime(new Date('2026-11-07T12:00:00Z'))
  const view = render(<CompactGameCard game={game} keyPlayers={data} />)
  const toggle = screen.getByRole('button', { name: 'Key Players' })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  expect(screen.queryByRole('region', { name: 'Key players' })).toBeNull()
  fireEvent.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'true')
  const region = screen.getByRole('region', { name: 'Key players' })
  const [away, home] = Array.from(region.querySelectorAll('[data-key-player]'))
  expect(away).toHaveAttribute('href', `/players/espn/2?from=${game.game_id}#prop-observation`)
  expect(within(away as HTMLElement).getByText('Sportsbook line').nextSibling).toHaveTextContent('19.5 · 2 books')
  expect(within(away as HTMLElement).getByText('L5 average (past games)').nextSibling).toHaveTextContent('20.0 n = 4')
  expect(within(away as HTMLElement).getByText('L5 hit rate').nextSibling).toHaveTextContent('75% 3 of 4 over')
  expect(away).toHaveTextContent('Only 4 published games.')
  expect(away.textContent).not.toMatch(/projection|projected|confidence/i)
  expect(home).toHaveAttribute('data-key-player', 'unavailable')
  expect(home).toHaveTextContent(game.home.name)
  expect(region).toHaveTextContent('among players with a published line')
  expect(screen.getByRole('link', { name: 'Open game' })).toHaveAttribute('href', `/games/${game.game_id}`)
  fireEvent.click(toggle)
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  view.unmount()
  jest.useRealTimers()
})

test('old odds are marked stale, and no line reads as no line rather than zero', () => {
  jest.useFakeTimers().setSystemTime(new Date('2026-11-08T12:00:00Z'))
  render(<CompactGameCard game={game} keyPlayers={{ ...data, home: { ...data.away!, athleteId: '9', line: null, books: 0, l5Hit: null } }} />)
  fireEvent.click(screen.getByRole('button', { name: 'Key Players' }))
  const [away, home] = Array.from(document.querySelectorAll('[data-key-player]'))
  expect(away.querySelector('[data-line]')).toHaveTextContent('stale')
  expect(home.querySelector('[data-line]')).toHaveTextContent('No line published')
  expect(home.querySelector('[data-l5-hit]')).toHaveTextContent('— no line')
  jest.useRealTimers()
})

test('with no line on either side the note says so', () => {
  render(<CompactGameCard game={game} keyPlayers={{ ...data, away: { ...data.away!, line: null, books: 0, l5Hit: null } }} />)
  fireEvent.click(screen.getByRole('button', { name: 'Key Players' }))
  expect(screen.getByRole('region', { name: 'Key players' })).toHaveTextContent('no sportsbook line is published for this game')
})

test('cards without key-player data render exactly as before', () => {
  render(<CompactGameCard game={game} />)
  expect(screen.queryByRole('button', { name: 'Key Players' })).toBeNull()
})
