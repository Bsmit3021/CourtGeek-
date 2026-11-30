/** Synthetic players and estimates test boundaries; they are never published. */
import { fireEvent, render, screen, within } from '@testing-library/react'
import ComparePage from '@/app/(app)/players/compare/page'
import { CompareSelectors } from '@/components/compare/CompareSelectors'
import { ComparisonView, PlayerCard } from '@/components/compare/ComparisonView'
import { PlayerProfileView } from '@/components/players/PlayerProfileView'
import { AllPlayersToday } from '@/components/today/AllPlayersToday'
import type { Cell, PublicPlayer } from '@/lib/betaForecastSchema'
import { getPlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'
import type { ComparedGame, ComparedPlayer } from '@/lib/playerComparison'
import { directoryForms, playerForm } from '@/lib/playerDirectory'
import type { PlayerProfile } from '@/lib/playerProfile'
import { analyzeHistory } from '@/lib/playerTrends'
import type { PlayerProjectionView } from '@/lib/playerProjection'
import type { SearchPlayer } from '@/lib/todaySearch'

const push = jest.fn()
jest.mock('next/navigation', () => ({ useRouter: () => ({ push }), notFound: jest.fn() }))
beforeEach(() => push.mockReset())

const players: SearchPlayer[] = [
  { id: '1', name: 'Ann Long', shortName: null, lastTeam: 'NY', currentTeam: 'NY', position: 'G' },
  { id: '2', name: 'Bo Short', shortName: null, lastTeam: 'NY', currentTeam: 'BOS', position: 'F' },
  { id: '9', name: 'Cy Departed', shortName: null, lastTeam: 'LAL' },
]
const field = (name: 'Player 1' | 'Player 2') => screen.getByRole('combobox', { name })
const type = (name: 'Player 1' | 'Player 2', value: string) => {
  fireEvent.focus(field(name))
  fireEvent.change(field(name), { target: { value } })
}

describe('selectors', () => {
  test('keyboard choice writes both identities to the URL', () => {
    render(<CompareSelectors players={players} selection={{ a: '1', b: null }} />)
    expect(field('Player 1')).toHaveValue('Ann Long')
    expect(screen.queryByRole('button', { name: /Swap/ })).toBeNull()
    type('Player 2', 'bo')
    expect(field('Player 2')).toHaveAttribute('aria-expanded', 'true')
    fireEvent.keyDown(field('Player 2'), { key: 'ArrowDown' })
    expect(screen.getByRole('option', { name: /Bo Short/ })).toHaveAttribute('aria-selected', 'true')
    expect(field('Player 2').getAttribute('aria-activedescendant')).toBe(screen.getByRole('option', { name: /Bo Short/ }).id)
    fireEvent.keyDown(field('Player 2'), { key: 'Enter' })
    expect(push).toHaveBeenCalledWith('/players/compare?a=espn:1&b=espn:2', { scroll: false })
  })

  test('swap exchanges the sides and remove clears one', () => {
    render(<CompareSelectors players={players} selection={{ a: '1', b: '2' }} />)
    fireEvent.click(screen.getByRole('button', { name: /Swap players/ }))
    expect(push).toHaveBeenLastCalledWith('/players/compare?a=espn:2&b=espn:1', { scroll: false })
    fireEvent.click(screen.getByRole('button', { name: 'Remove Ann Long' }))
    expect(push).toHaveBeenLastCalledWith('/players/compare?b=espn:2', { scroll: false })
  })

  test('the player on one side cannot be chosen on the other', () => {
    render(<CompareSelectors players={players} selection={{ a: '1', b: null }} />)
    type('Player 2', 'ann')
    expect(screen.queryByRole('option')).toBeNull()
    expect(screen.getByText('Ann Long is already selected on the other side.')).toBeInTheDocument()
    fireEvent.keyDown(field('Player 2'), { key: 'Enter' })
    expect(push).not.toHaveBeenCalled()
  })

  test('Escape restores the name, an unknown name says so, a click chooses', () => {
    render(<CompareSelectors players={players} selection={{ a: '1', b: null }} />)
    type('Player 1', 'zzz')
    expect(screen.getByText('No players match “zzz”.')).toBeInTheDocument()
    fireEvent.keyDown(field('Player 1'), { key: 'Escape' })
    expect(field('Player 1')).toHaveValue('Ann Long')
    type('Player 1', 'departed')
    expect(screen.getByRole('option', { name: /Cy Departed/ })).toHaveTextContent('Last game: LAL')
    fireEvent.click(screen.getByRole('option', { name: /Cy Departed/ }))
    expect(push).toHaveBeenCalledWith('/players/compare?a=espn:9', { scroll: false })
  })
})

const games = (count: number, pts: (i: number) => number | null): ComparedGame[] =>
  Array.from({ length: count }, (_, i) => ({ gameId: `g${i}`, dateUtc: `2026-11-${String(i + 1).padStart(2, '0')}T20:00:00Z`,
    opponent: 'BOS', home: true, min: 30, pts: pts(i), reb: 0, ast: 3 }))
const compared = (id: string, name: string, rows: ComparedGame[], projection: PlayerProjectionView = { status: 'unavailable', reason: 'not_listed' }): ComparedPlayer => {
  const history = { players: { [`espn:${id}`]: { completed_observations: rows.length,
    observations: rows.map((g) => ({ minutes: g.min, pts: g.pts, reb: g.reb, ast: g.ast })) } } } as never
  return { id, name, position: 'G', team: 'NY', lastTeam: 'NY', games: rows, completed: rows.length, didNotPlay: 0,
    form: playerForm({ athleteId: id }, history), trends: analyzeHistory(rows), nextGame: null, projection }
}
const cell = (value: number | null, reason: string | null = null): Cell => ({ value, reason })
const estimate = (id: string, gameId: string, status: 'upcoming' | 'started' = 'upcoming', over: Partial<PublicPlayer> = {}): PlayerProjectionView => ({
  status, publishedAt: '2026-11-29T10:00:00Z', outdated: false,
  game: { game_id: gameId, fixture: 'NY @ BOS', tipoff_utc: '2026-11-30T00:00:00Z', timing: { mode: 'pregame', issued_at_utc: '2026-11-29T09:00:00Z', note: null } },
  player: { athlete_id: id, name: id, team: 'NY', opponent: 'BOS', participation: 0.5, minutes: cell(30),
    stats: { pts: cell(0), reb: cell(null, 'opponent_history_stale'), ast: cell(4.25) }, reasons: [], ...over },
})
const value = (table: string, row: string, side: 'a' | 'b') =>
  document.querySelector(`[data-compare-table="${table}"] [data-compare-row="${row}"] [data-side="${side}"]`)!

describe('comparison', () => {
  const long = compared('1', 'Ann Long', games(20, (i) => i))
  const short = compared('2', 'Bo Short', games(8, (i) => (i === 3 ? null : 10)))
  const none = compared('3', 'Di Unused', [])

  test('different samples are announced, with per-statistic sample sizes', () => {
    render(<ComparisonView players={{ a: long, b: short }} />)
    expect(document.querySelector('[data-sample-notice="different"]'))
      .toHaveTextContent('Ann Long: 20 appearances, Nov 1 – Nov 20. Bo Short: 8 appearances, Nov 1 – Nov 8.')
    expect(value('recent', 'pts', 'a')).toHaveTextContent('9.520 GP')
    expect(value('recent', 'pts', 'b')).toHaveTextContent('Higher: 10.07 GP')
    // Equal figures rank neither side; a real zero is shown.
    expect(value('recent', 'reb', 'a')).toHaveTextContent('0.020 GP')
    expect(document.querySelector('[data-compare-row="reb"] [data-higher]')).toBeNull()
  })

  test('trends and consistency come from the shared definitions or say why not', () => {
    render(<ComparisonView players={{ a: long, b: short }} />)
    expect(value('trends', 'pts', 'a')).toHaveTextContent('Trending Up+10.0Last 10: 14.5Prior 10: 4.5')
    expect(value('trends', 'pts', 'b')).toHaveTextContent('Insufficient historyneeds 10 completed appearances, has 8')
    expect(value('consistency', 'pts-median', 'a')).toHaveTextContent('9.5')
    expect(value('consistency', 'pts-observed', 'a')).toHaveTextContent('0–19')
    expect(value('consistency', 'pts-typical', 'a')).toHaveTextContent('4.8–14.3')
    expect(value('consistency', 'pts-variation', 'a')).toHaveTextContent('±5.9')
    expect(value('consistency', 'reb-median', 'a')).toHaveTextContent('0')
    expect(value('consistency', 'pts-median', 'b')).toHaveTextContent('—')
    expect(value('consistency', 'pts-games', 'b')).toHaveTextContent('Insufficient history')
  })

  test('unequal trend windows are called out', () => {
    render(<ComparisonView players={{ a: long, b: compared('4', 'Ed Mid', games(12, () => 5)) }} />)
    expect(document.querySelector('[data-window-notice]')).toHaveTextContent('Ann Long compares 10-game runs, Ed Mid 6-game runs')
  })

  test('the chart leaves gaps, plots zero and switches statistic', () => {
    render(<ComparisonView players={{ a: long, b: short }} />)
    const points = (side: string) => document.querySelectorAll(`[data-series="${side}"] [data-point]`)
    expect([points('a').length, points('b').length]).toEqual([20, 7])
    expect(document.querySelector('[data-series="a"] [data-point="0"]')).toBeInTheDocument()
    const slider = screen.getByRole('slider', { name: 'Inspect an appearance' })
    expect(slider).toHaveAttribute('aria-valuetext', expect.stringContaining('Latest appearance. Ann Long: 19 (Nov 20 vs BOS). Bo Short: 10'))
    fireEvent.change(slider, { target: { value: '4' } })
    expect(document.querySelector('[data-chart-readout]')).toHaveTextContent('15 appearances earlier')
    expect(document.querySelector('[data-chart-readout]')).toHaveTextContent('Bo Short: no appearance this far back')
    fireEvent.click(screen.getByRole('button', { name: 'Chart rebounds' }))
    expect(document.querySelector('[data-comparison-chart="reb"]')).toBeInTheDocument()
    expect(points('b')).toHaveLength(8)
  })

  test('a player with no games is shown without numbers', () => {
    render(<ComparisonView players={{ a: none, b: compared('5', 'Fi None', []) }} />)
    expect(value('recent', 'pts', 'a')).toHaveTextContent('—0 GP')
    expect(screen.getByText('Neither player has a recorded appearance to chart.')).toBeInTheDocument()
    expect(document.querySelector('[data-projections="none"]')).toHaveTextContent(
      'No estimate is published for either player. Estimates cover only players in the listed games. Player projections generally appear within 14 hours of tip-off, subject to successful publication.')
    expect(document.querySelector('[data-compare-table="projections"]')).toBeNull()
  })

  test('estimates keep conditioning, zeros, reasons and game differences', () => {
    render(<ComparisonView players={{
      a: compared('1', 'Ann Long', [], estimate('1', 'g1')),
      b: compared('2', 'Bo Short', [], estimate('2', 'g2', 'started', { participation: null })),
    }} />)
    expect(value('projections', 'pts', 'a')).toHaveTextContent('0.0')
    expect(value('projections', 'reb', 'a')).toHaveTextContent('—Opponent data is out of date')
    expect(value('projections', 'play', 'a')).toHaveTextContent('50%')
    expect(value('projections', 'play', 'b')).toHaveTextContent('—')
    expect(document.querySelector('[data-projection-games="different"]')).toBeInTheDocument()
    expect(document.querySelector('[data-stale="started"]')).toHaveTextContent('Bo Short')
    expect(document.querySelector('#upcoming-projections')).toHaveTextContent('assume the player appears and are not reduced for the chance of sitting out')
  })

  test('one unlisted player is named and left blank', () => {
    render(<ComparisonView players={{ a: compared('1', 'Ann Long', [], estimate('1', 'g1')), b: short }} />)
    expect(document.querySelector('[data-projection-missing="2"]')).toHaveTextContent('No estimate is published for Bo Short.')
    expect(value('projections', 'pts', 'b')).toHaveTextContent('—')
    expect(document.querySelector('[data-projection-games]')).toBeNull()
  })

  test('a card links to the profile and states history length and next game', () => {
    render(<PlayerCard side="a" player={{ ...long, completed: 23 }} logos={{}} />)
    expect(screen.getByRole('link', { name: 'Ann Long' })).toHaveAttribute('href', '/players/espn/1')
    expect(document.querySelector('[data-history-length]')).toHaveTextContent('20 appearances, Nov 1 – Nov 20 (latest of 23 this season)')
    expect(document.querySelector('[data-next-game="none"]')).toHaveTextContent('None in the published schedule')
  })
})

describe('page over the published artifacts', () => {
  const ids = Object.keys(getPlayerHistoryArtifact()!.players).slice(0, 2).map((key) => key.split(':')[1])
  const show = async (query: Record<string, string>) => render(await ComparePage({ searchParams: Promise.resolve(query) }))

  test('a shared link renders both players', async () => {
    await show({ a: `espn:${ids[0]}`, b: `espn:${ids[1]}` })
    expect(document.querySelectorAll('[data-compare-card]')).toHaveLength(2)
    for (const name of ['Recent performance', 'Performance trends', 'Consistency', 'Upcoming projections']) {
      expect(screen.getByRole('heading', { name })).toBeInTheDocument()
    }
    expect(document.querySelector('[data-freshness]')).toBeInTheDocument()
  })

  test('nothing, one player, a duplicate and an unknown id each say what to do', async () => {
    const empty = await show({})
    expect(document.querySelector('[data-compare-prompt]')).toHaveTextContent('Choose two players')
    empty.unmount()
    const duplicate = await show({ a: `espn:${ids[0]}`, b: `espn:${ids[0]}` })
    expect(screen.getByRole('alert')).toHaveTextContent('cannot be compared with themselves')
    expect(document.querySelectorAll('[data-compare-card]')).toHaveLength(1)
    expect(document.querySelector('[data-compare-prompt]')).toHaveTextContent('Choose a second player')
    duplicate.unmount()
    await show({ a: 'espn:999999999' })
    expect(screen.getByRole('alert')).toHaveTextContent('first player in this link is not in the published player catalog')
    expect(document.querySelector('[data-compare-card]')).toBeNull()
  })
})

test('the directory lists off-slate players and can narrow to the slate', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as never
  const slate = { athleteId: '1', name: 'Ann Long', team: 'NY', position: 'G', opponent: 'BOS', home: true, gameId: 'g1', commence: '', dates: [], gamesObserved: 0,
    prominence: { tier: 0, minutes: 0, production: 0, games: 0 }, markets: Object.fromEntries(['pts', 'reb', 'ast'].map((k) => [k, { line: null, books: 0, price: null, l5: null, l10: null, values: [] }])) } as never
  const offSlate = [{ athleteId: '9', name: 'Cy Departed', team: null, position: null, lastTeam: 'LAL' }]
  render(<AllPlayersToday teamNames={{ NY: 'New York Knicks', BOS: 'Boston Celtics' }} offSlate={offSlate} roleRank={{ '9': 0, '1': 1 }}
    forms={directoryForms([slate, ...offSlate], null)}
    data={{ games: [{ gameId: 'g1', commence: '', home: 'NY', away: 'BOS', lines: 'not_posted' }], players: [slate], oddsGeneratedAt: null, historyGeneratedAt: null, rosterRetrievedAt: null }} />)
  const ids = () => Array.from(document.querySelectorAll('[data-slate-player]')).map((r) => r.getAttribute('data-slate-player'))
  expect(ids()).toEqual(['9', '1'])
  const row = document.querySelector('[data-slate-player="9"]') as HTMLElement
  expect(row).toHaveTextContent('Last game: LAL')
  expect(row).toHaveTextContent('Not on this slate')
  expect(row.querySelector('[data-availability]')).toBeNull()
  expect(within(row).getByRole('link')).toHaveAttribute('href', '/players/espn/9')
  fireEvent.click(screen.getByRole('button', { name: 'On this slate (1)' }))
  expect(ids()).toEqual(['1'])
  fireEvent.click(screen.getByRole('button', { name: 'All players (2)' }))
  fireEvent.change(screen.getByRole('combobox', { name: 'Game' }), { target: { value: 'g1' } })
  expect(ids()).toEqual(['1'])
})

test('a profile offers comparison only when the page can show the player', () => {
  const profile = { status: 'context_required', identity: { provider: 'espn', id: '1' }, game: null } as unknown as PlayerProfile
  const view = render(<PlayerProfileView profile={profile} compare="/players/compare?a=espn:1" />)
  expect(screen.getByRole('link', { name: 'Compare player' })).toHaveAttribute('href', '/players/compare?a=espn:1')
  view.rerender(<PlayerProfileView profile={profile} compare={null} />)
  expect(screen.queryByRole('link', { name: 'Compare player' })).toBeNull()
})
