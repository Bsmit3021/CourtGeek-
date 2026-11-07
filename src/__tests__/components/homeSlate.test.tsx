import { render, screen, within } from '@testing-library/react'
import HomePage from '@/app/(app)/page'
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

test('preseason publication and zero settled regular-season forecasts are honest context', () => {
  const view = render(<HomePage />)
  expect(screen.getByText(/preseason publication/)).toHaveTextContent('No settled regular-season forecasts yet.')
  expect(screen.getByText(/Preseason exhibition forecasts are unavailable/)).toBeInTheDocument()
  expect(view.container.querySelectorAll('#home-games article')).toHaveLength(3)
  expect(view.container.querySelector('#home-season-outlook')).not.toHaveAttribute('open')
  expect(screen.queryByRole('navigation', { name: 'Explore CourtGeek' })).not.toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: /Players & box scores/i })).not.toBeInTheDocument()
  expect(screen.getByText(/preseason publication/).closest('details')).not.toHaveAttribute('open')
  expect(screen.queryByRole('article', { name: 'Selected matchup' })).not.toBeInTheDocument()
})

test('missing and empty publications show useful browsing links without manufactured games', () => {
  jest.mocked(getGameForecasts).mockReturnValue(null)
  const view = render(<HomePage />)
  expect(screen.getByRole('heading', { name: 'Published schedule unavailable' })).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Completed seasons →' })).not.toBeInTheDocument()
  expect(view.container.querySelector('[data-game-id]')).toBeNull()
  jest.mocked(getGameForecasts).mockReturnValue({ ...forecast, games: [] })
  view.rerender(<HomePage />)
  expect(screen.getByRole('heading', { name: 'Published schedule unavailable' })).toBeInTheDocument()
  expect(view.container.querySelector('[data-game-id]')).toBeNull()
})

test('date chip computed names retain the visible short label with month and year context', () => {
  render(<HomePage />)
  const dates = screen.getByRole('navigation', { name: 'Published game dates' })
  const chip = within(dates).getByRole('link', { name: 'Tue 20, October 2026' })
  expect(chip).toHaveAccessibleName('Tue 20, October 2026')
  expect(chip).toHaveTextContent('Tue 20')
  expect(chip).toHaveAttribute('href', '/games?date=2026-10-20')
})

test('a different season or absent live record does not invent a zero settled count', () => {
  jest.mocked(getLiveRecord).mockReturnValue({ season: 2026, n: 0 } as LiveRecord)
  const view = render(<HomePage />)
  expect(screen.queryByText(/No settled regular-season forecasts yet/)).not.toBeInTheDocument()
  jest.mocked(getLiveRecord).mockReturnValue(null)
  view.rerender(<HomePage />)
  expect(screen.queryByText(/No settled regular-season forecasts yet/)).not.toBeInTheDocument()
})

test('section order is search then games, and NBA Teams has moved to Season', () => {
  const view = render(<HomePage />)
  const search = screen.getByRole('combobox')
  const games = view.container.querySelector('#home-games')!
  expect(search.compareDocumentPosition(games) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  expect(view.container.querySelector('#home-teams')).toBeNull()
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
