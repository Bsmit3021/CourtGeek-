import { render, screen } from '@testing-library/react'
import HomePage from '@/app/(app)/page'
import PlayersPage from '@/app/(app)/players/page'
import SeasonPage from '@/app/(app)/season/page'
import openingSlate from '@/components/schedule/__tests__/fixtures/opening-slate.json'
import { getGameForecasts, getLiveRecord, getPowerRatings, getSeasonProjections } from '@/lib/artifacts'
import { pct } from '@/lib/format'
import type { GameForecasts, LiveRecord } from '@/lib/artifacts'

jest.mock('@/components/live/LiveScores', () => ({ useLiveScores: () => ({}) }))
jest.mock('next/navigation', () => ({ useRouter: () => ({ push: jest.fn() }) }))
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
afterEach(() => jest.useRealTimers())

test('Today is the dashboard: no game cards, no MVP, and not the directory', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  const view = render(<HomePage />)
  expect(screen.getByRole('heading', { level: 1, name: 'NBA' })).toBeInTheDocument()
  expect(view.container.querySelector('[data-game-id]')).toBeNull()
  expect(view.container.querySelector('#home-games')).toBeNull()
  expect(view.container.querySelector('#home-mvp')).toBeNull()
  expect(view.container.querySelector('#home-season-outlook')).toBeNull()
  // The full directory moved to /players (owner instruction 2026-11-18).
  // Today answers "what is on tonight"; it no longer also tries to be the
  // place you find one player among four hundred.
  expect(view.container.querySelector('#all-players')).toBeNull()
  expect(view.container.querySelector('[data-trending-props]')).toBeNull()
  expect(screen.getByRole('link', { name: /Scores & matchups/ })).toHaveAttribute('href', '/games?date=2026-10-20')
})

test('Players is the directory: All Players, then Trending', () => {
  global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
  const view = render(<PlayersPage />)
  expect(screen.getByRole('heading', { level: 1, name: 'Every player on the slate' })).toBeInTheDocument()
  const [all, trending] = ['#all-players', '[data-trending-props]'].map(s => view.container.querySelector(s)!)
  expect(all).toBeInTheDocument()
  expect(trending).toBeInTheDocument()
  expect(all.compareDocumentPosition(trending) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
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
  const todayDate = today.getByRole('link', { name: /Scores & matchups/ }).getAttribute('href')
  today.unmount()
  const players = render(<PlayersPage />)
  expect(players.getByRole('link', { name: /scores & matchups/ }).getAttribute('href')).toBe(todayDate)
})

test('Players shows the honest empty state when nothing is published', () => {
  jest.mocked(getGameForecasts).mockReturnValue(null)
  const view = render(<PlayersPage />)
  expect(screen.getByRole('heading', { name: 'No slate published' })).toBeInTheDocument()
  expect(view.container.querySelector('#all-players')).toBeNull()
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

test('Season keeps teams and conference standings; projection charts moved to Projections', () => {
  const view = render(<SeasonPage />)
  expect(screen.getByRole('heading', { level: 2, name: 'Eastern Conference' })).toBeInTheDocument()
  expect(screen.getByRole('heading', { level: 2, name: 'Western Conference' })).toBeInTheDocument()
  expect(screen.queryByText('Where the season finishes')).not.toBeInTheDocument()
  expect(screen.queryByText(/title race/i)).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Projections →' })).toHaveAttribute('href', '/projections')
})

test('NBA Teams leads the Season page', () => {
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
