import { fireEvent, render, screen } from '@testing-library/react'
import HomePage from '@/app/(app)/page'
import GamesPage from '@/app/(app)/games/page'
import PlayersPage from '@/app/(app)/players/page'
import SeasonPage from '@/app/(app)/season/page'
import openingSlate from '@/components/schedule/__tests__/fixtures/opening-slate.json'
import { getGameForecasts, getLiveRecord, getPowerRatings, getSeasonProjections } from '@/lib/artifacts'
import { pct } from '@/lib/format'
import type { GameForecasts, LiveRecord } from '@/lib/artifacts'

jest.mock('@/components/live/LiveScores', () => ({ useLiveScores: () => ({}),
  useLiveScoreboard: () => ({ scores: {}, status: 'ok' }) }))
jest.mock('next/navigation', () => ({ useRouter: () => ({ push: jest.fn() }),
  useSearchParams: () => new URLSearchParams(window.location.search) }))
jest.mock('@/lib/artifacts', () => ({ ...jest.requireActual('@/lib/artifacts'),
  getGameForecasts: jest.fn(), getLiveRecord: jest.fn(),
  getSeasonProjections: jest.fn(jest.requireActual('@/lib/artifacts').getSeasonProjections) }))
const forecast = { season: 2027, season_start: '2026-10-20T19:00:00Z', generated_at: '2026-10-11T16:32:23Z',
  trained_through: '2026-06-14T00:30:00Z', games: openingSlate, n_games: 3, n_priced: 0, n_flagged: 0 } as GameForecasts
// Today shows the slate for the Eastern date at render; pin the clock to the
// fixture's morning so its Oct 20 slate is "today".
beforeEach(() => {
  jest.useFakeTimers({ doNotFake: ['setTimeout', 'setInterval', 'clearTimeout', 'clearInterval', 'nextTick', 'setImmediate', 'queueMicrotask'] })
  jest.setSystemTime(new Date('2026-10-20T14:00:00Z'))
  jest.mocked(getGameForecasts).mockReturnValue(forecast)
  jest.mocked(getLiveRecord).mockReturnValue({ season: 2027, n: 0 } as LiveRecord)
})
afterEach(() => { jest.useRealTimers(); window.history.replaceState(null, '', '/') })

test('Today leads with the games, Trending Players beside them, no standings and no banner', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  const view = render(<HomePage />)
  expect(screen.getByRole('heading', { level: 1, name: 'Today' })).toBeInTheDocument()
  const cards = view.container.querySelectorAll('[data-game-id]')
  expect(cards.length).toBeGreaterThan(0)
  for (const card of cards) expect(card).toHaveAttribute('href', `/games/${card.getAttribute('data-game-id')}`)
  const [slate, trending, players, preview] = ['[aria-label="Daily slate"]', '[data-trending-players]', '[data-today-players]', '[data-projection-preview]']
    .map(selector => view.container.querySelector(selector)!)
  expect(screen.getByRole('complementary', { name: 'Trending players' })).toContainElement(trending as HTMLElement)
  for (const [before, after] of [[slate, trending], [trending, players], [players, preview]]) {
    expect(before.compareDocumentPosition(after) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  }
  expect(view.container.querySelector('[data-standings-panel]')).toBeNull()
  expect(screen.queryByText('Standings')).toBeNull()
  expect(view.container.querySelector('#today-hero-title')).toBeNull()
  expect(screen.queryByRole('link', { name: /Scores & matchups/ })).toBeNull()
  expect(view.container.querySelector('#all-players')).toBeNull()
  expect(view.container.querySelector('[data-trending-props]')).toBeNull()
  expect(view.container.textContent).not.toMatch(/coming soon|last ten|Trending Player Props/i)
  expect(view.container.textContent).toMatch(/last 20 completed appearances/)
  // Today is the compact view; the filters live on Games.
  expect(screen.queryByRole('group', { name: 'Game status' })).toBeNull()
  expect(screen.getByRole('link', { name: 'Filters and full schedule →' })).toHaveAttribute('href', '/games?date=2026-10-20')
})

test('Today moves between dates, and its players follow only the days they belong to', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  const view = render(<HomePage />)
  expect(screen.getByRole('heading', { name: 'Tuesday, October 20' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: /: Monday, October 19, 0 published games$/ }))
  expect(window.location.search).toBe('?date=2026-10-19')
  expect(screen.getByRole('heading', { name: 'No published games in this view' })).toBeInTheDocument()
  expect(view.container.querySelector('[data-today-players]')).toBeNull()
  expect(view.container.querySelector('[data-trending-players]')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Next published slate' }))
  expect(view.container.querySelector('[data-today-players]')).toBeInTheDocument()
  expect(view.container.querySelector('[data-trending-players]')).toBeInTheDocument()
})

test('Players is the directory, without the sportsbook trending section', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  const view = render(<PlayersPage />)
  expect(screen.getByRole('heading', { level: 1, name: 'Players' })).toBeInTheDocument()
  expect(view.container.querySelector('#all-players')).toBeInTheDocument()
  expect(view.container.querySelector('[data-trending-props]')).toBeNull()
  expect(screen.queryByText(/Trending Player Props/)).toBeNull()
  expect(view.container.querySelector('#home-teams')).toBeNull()
  expect(screen.getByRole('link', { name: /3 games · scores & matchups/ })).toHaveAttribute('href', '/games?date=2026-10-20')
})

// The slate-wide typeahead belongs to Today, where it is the only way to
// reach a player who is not on tonight's card. On Players it sat two inches
// above the directory's own search box and did nearly the same job.
test('the shell typeahead is on Today and not on Players', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  const today = render(<HomePage />)
  expect(today.container.querySelector('[aria-autocomplete="list"]')).toBeInTheDocument()
  today.unmount()

  const players = render(<PlayersPage />)
  expect(players.container.querySelector('[aria-autocomplete="list"]')).toBeNull()
  // The directory's own search is untouched, so nothing was taken away.
  expect(players.container.querySelector('#all-players input[type="search"]')).toBeInTheDocument()
})

test('both pages read the same slate, so neither can roll over without the other', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  const today = render(<HomePage />)
  const todayDate = today.getByRole('link', { name: /full schedule/ }).getAttribute('href')
  today.unmount()
  const players = render(<PlayersPage />)
  expect(players.getByRole('link', { name: /scores & matchups/ }).getAttribute('href')).toBe(todayDate)
})

test('Players without a slate says so and still lists the catalog, with no slate controls', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  jest.mocked(getGameForecasts).mockReturnValue(null)
  const view = render(<PlayersPage />)
  expect(screen.getByRole('heading', { name: 'No slate published' })).toBeInTheDocument()
  const rows = view.container.querySelectorAll('#all-players [data-slate-player]')
  expect(rows.length).toBeGreaterThan(0)
  expect(rows[0].querySelector('a')!.getAttribute('href')).toMatch(/^\/players\/espn\/\d+$/)
  expect(view.queryByRole('combobox', { name: 'Game' })).toBeNull()
  expect(view.queryByRole('group', { name: 'Players shown' })).toBeNull()
  expect(view.queryByRole('group', { name: 'Line statistic' })).toBeNull()
  expect(view.container.querySelector('[data-line], [data-line-compact], [data-availability]')).toBeNull()
  expect(global.fetch).not.toHaveBeenCalled()
})

test('a missing or empty publication shows an honest empty state and no players', () => {
  jest.mocked(getGameForecasts).mockReturnValue(null)
  const view = render(<HomePage />)
  expect(screen.getByRole('heading', { name: 'No slate published' })).toBeInTheDocument()
  expect(view.container.querySelector('[data-slate-player]')).toBeNull()
  jest.mocked(getGameForecasts).mockReturnValue({ ...forecast, games: [] })
  view.rerender(<HomePage />)
  expect(screen.getByRole('heading', { name: 'No slate published' })).toBeInTheDocument()
})

test('Teams keeps the projected standings; projection charts stay on Season Projections', () => {
  const view = render(<SeasonPage />)
  expect(screen.getByRole('heading', { level: 2, name: 'Projected standings' })).toBeInTheDocument()
  expect(screen.getByRole('heading', { level: 3, name: 'Eastern Conference' })).toBeInTheDocument()
  expect(screen.getByRole('heading', { level: 3, name: 'Western Conference' })).toBeInTheDocument()
  expect(screen.queryByText('Projected wins')).not.toBeInTheDocument()
  expect(screen.queryByText(/title chances over time/i)).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Season projections' })).toHaveAttribute('href', '/projections')
  expect(view.container.querySelector('a[href^="/standings"]')).toBeNull()
  expect(screen.queryByRole('link', { name: /head.to.head/i })).toBeNull()
  expect(view.container.querySelector('a[href^="/predict"], a[href^="/players/compare"]')).toBeNull()
  expect(view.container.querySelector('#projected-standings')).toHaveTextContent('Projections, not results.')
})

test('projected standings show every team’s published figures in projected order, unchanged', () => {
  const view = render(<SeasonPage />)
  const projections = getSeasonProjections()!
  const ratings = getPowerRatings()!
  const rows = [...view.container.querySelectorAll('[data-projected-team]')]
  expect(rows).toHaveLength(30)
  const east = projections.teams.filter(t => t.conference === 'Eastern Conference').sort((a, b) => b.wins - a.wins)
  const first = ratings.teams.find(t => t.team_id === east[0].team_id)!
  expect(rows[0]).toHaveAttribute('data-projected-team', first.abbreviation)
  for (const value of [`${east[0].current_wins}–${east[0].current_losses}`, `${east[0].wins.toFixed(1)}–${east[0].losses.toFixed(1)}`,
    pct(east[0].p_playoffs, 0), pct(east[0].p_play_in, 0), pct(east[0].p_conference_title), pct(east[0].p_championship)]) {
    expect(rows[0]).toHaveTextContent(value)
  }
  expect(rows[0].querySelector('a')).toHaveAttribute('href', `/teams/${first.abbreviation}`)
  expect(rows.filter(row => row.hasAttribute('data-cut'))).toHaveLength(4)
})

test('the Teams page leads with the 30 teams', () => {
  const view = render(<SeasonPage />)
  const teams = view.container.querySelector('#home-teams')!
  expect(view.container.firstElementChild!.firstElementChild).toBe(teams)
})

test('all 30 team cards render with published projections and no Elo or projected record', () => {
  const view = render(<SeasonPage />)
  const cards = view.container.querySelectorAll('[data-team-card]')
  expect(cards).toHaveLength(30)
  const projections = getSeasonProjections()!
  const ratings = getPowerRatings()!
  const boston = ratings.teams.find(t => t.abbreviation === 'BOS')!
  const projection = projections.teams.find(t => t.team_id === boston.team_id)!
  const card = view.container.querySelector('[data-team-card="BOS"]')!
  expect(card).toHaveTextContent(pct(projection.p_playoffs, 0))
  expect(card).toHaveTextContent(pct(projection.p_championship))
  expect(card).toHaveAttribute('href', '/teams/BOS')
  expect(card).not.toHaveTextContent(String(Math.round(boston.elo)))
  expect(card.textContent).not.toMatch(/elo|projected/i)
})

test('unpublished projections say unavailable on every card, never zero', () => {
  jest.mocked(getSeasonProjections).mockReturnValueOnce(null)
  const view = render(<SeasonPage />)
  const cards = view.container.querySelectorAll('[data-team-card]')
  expect(cards).toHaveLength(30)
  expect(cards[0]).toHaveTextContent('Playoffs Unavailable')
  expect(cards[0]).toHaveTextContent('Title Unavailable')
})

test('without a season projection the standings say so and no table is invented', () => {
  jest.mocked(getSeasonProjections).mockReturnValueOnce(null)
  const view = render(<SeasonPage />)
  expect(view.container.querySelector('table')).toBeNull()
  expect(screen.getByText(/Projected standings are unavailable/)).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Projected standings' })).toBeNull()
})

test('Games keeps the standings beside its games', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  const view = render(<GamesPage />)
  expect(screen.getByRole('complementary', { name: 'League standings' }).querySelector('[data-standings-panel]')).toBeInTheDocument()
  expect(view.container.querySelector('[data-trending-players]')).toBeNull()
})
