import { act, fireEvent, render, screen, within } from '@testing-library/react'

import { DailySlate } from '@/components/schedule/DailySlate'
import type { GameForecast } from '@/lib/artifacts'
import type { LiveScore } from '@/lib/espnLive'

let mockScores: Record<string, LiveScore> = {}
let mockRead: 'loading' | 'ok' | 'unavailable' = 'ok'
jest.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams(window.location.search) }))
jest.mock('@/components/live/LiveScores', () => ({
  useLiveScoreboard: () => ({ scores: mockScores, status: mockRead }) }))

const side = (abbreviation: string, name: string) =>
  ({ team_id: 1, name, abbreviation, conference: 'East', logo: null, elo: 1500 })
const game = (id: string, date: string, home = side('BOS', 'Boston Celtics'), away = side('DET', 'Detroit Pistons')): GameForecast => ({
  game_id: id, date_utc: date, venue: 'X', neutral_site: false, home, away,
  p_home: 0.5, p_away: 0.5, exp_margin: 0, exp_total: 220, exp_home_score: 110, exp_away_score: 110, margin_sd: 12, total_sd: 20,
})
// All on Wednesday Nov 11 ET, except the last.
const GAMES = [
  game('done', '2026-11-11T17:00:00Z'), game('now', '2026-11-11T23:00:00Z'),
  game('later', '2026-11-12T02:00:00Z', side('LAL', 'Los Angeles Lakers'), side('MEM', 'Memphis Grizzlies')),
  game('thu', '2026-11-13T00:30:00Z'),
]
const live = (id: string, over: Partial<LiveScore>): LiveScore => ({
  id, state: 'in', completed: false, period: 2, displayClock: '4:12', homeScore: 50, awayScore: 47, startUtc: null, ...over,
})
const cards = () => Array.from(document.querySelectorAll('[data-game-id]')).map(a => a.getAttribute('data-game-id'))
const filter = (name: string) => within(screen.getByRole('group', { name: 'Game status' }))
  .getByRole('button', { name: new RegExp(`^${name}`) })

beforeEach(() => {
  jest.useFakeTimers({ doNotFake: ['nextTick', 'queueMicrotask'] })
  jest.setSystemTime(new Date('2026-11-11T23:30:00Z'))
  mockRead = 'ok'
  mockScores = { done: live('done', { state: 'post', completed: true }), now: live('now', {}) }
  window.history.replaceState(null, '', '/games')
})
afterEach(() => { jest.useRealTimers(); window.history.replaceState(null, '', '/') })
const show = (props: Partial<React.ComponentProps<typeof DailySlate>> = {}) =>
  render(<DailySlate games={GAMES} initialDay="2026-11-11" {...props} />)

test('All Games orders by state, and each filter narrows to its own', () => {
  show()
  expect(cards()).toEqual(['now', 'later', 'done'])
  expect(Array.from(document.querySelectorAll('[data-game-id]')).map(a => a.getAttribute('data-status'))).toEqual(['live', 'upcoming', 'final'])
  expect(filter('All Games')).toHaveAttribute('aria-pressed', 'true')
  for (const [name, ids, query] of [['Live', ['now'], 'live'], ['Upcoming', ['later'], 'upcoming'], ['Final', ['done'], 'final']] as const) {
    expect(filter(name)).toHaveTextContent(`${name}1`)
    fireEvent.click(filter(name))
    expect(cards()).toEqual(ids)
    expect(filter(name)).toHaveAttribute('aria-pressed', 'true')
    expect(window.location.search).toBe(`?date=2026-11-11&status=${query}`)
  }
  fireEvent.click(filter('All Games'))
  expect(window.location.search).toBe('?date=2026-11-11')
})

test('a filter and team arrive from the URL and survive history', () => {
  window.history.replaceState(null, '', '/games?date=2026-11-11&status=upcoming&team=LAL')
  show()
  expect(cards()).toEqual(['later'])
  expect(screen.getByRole('combobox', { name: 'Filter by franchise' })).toHaveValue('LAL')
  act(() => {
    window.history.replaceState(null, '', '/games?date=2026-11-11&status=nonsense')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })
  expect(cards()).toHaveLength(3)
})

test('an empty filter says so and offers every game back', () => {
  mockScores = {}
  jest.setSystemTime(new Date('2026-11-11T12:00:00Z'))
  show()
  fireEvent.click(filter('Final'))
  expect(screen.getByRole('heading', { name: 'No final games in this view' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Show all games' }))
  expect(cards()).toHaveLength(3)
})

test.each([
  ['loading', 'Checking live scores…', 'Checking score'],
  ['unavailable', 'Live scores are unavailable right now.', 'Status unavailable'],
] as const)('while the scoreboard is %s, passed tip-offs are not called upcoming', (read, notice, label) => {
  mockScores = {}; mockRead = read
  show()
  expect(screen.getByText(notice, { exact: false, selector: '[data-scoreboard]' })).toBeInTheDocument()
  expect(document.querySelector('[data-game-id="done"]')).toHaveTextContent(label)
  expect(document.querySelector('[data-game-id="later"]')).toHaveTextContent('Upcoming')
  fireEvent.click(filter('Upcoming'))
  expect(cards()).toEqual(['later'])
})

test('the date strip, arrows and date field move between days and keep every game link', () => {
  show()
  const strip = screen.getByRole('navigation', { name: 'Dates near selected day' })
  expect(within(strip).getAllByRole('button')).toHaveLength(7)
  expect(within(strip).getByRole('button', { name: /Wednesday, November 11, 3 published games/ }))
    .toHaveAttribute('aria-current', 'date')
  expect(screen.getByRole('button', { name: 'Previous published slate' })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: 'Next published slate' }))
  expect(cards()).toEqual(['thu'])
  expect(document.querySelector('[data-game-id="thu"]')).toHaveAttribute('href', '/games/thu')
  fireEvent.change(screen.getByLabelText('Game date'), { target: { value: '2026-11-20' } })
  expect(screen.getByRole('heading', { name: 'No published games in this view' })).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Today' }))
  expect(cards()).toHaveLength(3)
})

test('the compact view has no filters and ignores their query', () => {
  window.history.replaceState(null, '', '/?date=2026-11-11&status=final&team=LAL')
  show({ compact: true })
  expect(screen.queryByRole('group', { name: 'Game status' })).toBeNull()
  expect(screen.queryByRole('combobox')).toBeNull()
  expect(cards()).toHaveLength(3)
})

test('a date past the bundled window points to Games instead of claiming there are no games', () => {
  window.history.replaceState(null, '', '/?date=2026-12-01')
  show({ compact: true, through: '2026-11-12' })
  expect(screen.getByRole('heading', { name: 'This date is on the Games page' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Open this date in Games →' })).toHaveAttribute('href', '/games?date=2026-12-01')
})

test('a day without its aside says so on the reader\'s day only, and a passed one is withdrawn', () => {
  const view = show({ compact: true, asideLabel: 'Trending players', dayAsides: { '2026-11-10': <p>Old trends</p> } })
  expect(screen.getByRole('status')).toHaveTextContent("Trending players for this date aren't published yet")
  act(() => {
    window.history.replaceState(null, '', '/?date=2026-11-10')
    window.dispatchEvent(new PopStateEvent('popstate'))
  })
  expect(screen.queryByText('Old trends')).toBeNull()
  expect(screen.queryByRole('complementary')).toBeNull()
  view.unmount()
})

test('a publication with nothing on or after the reader\'s day says it is behind', () => {
  jest.setSystemTime(new Date('2026-12-20T15:00:00Z'))
  show({ compact: true })
  expect(screen.getByText(/schedule isn't published yet/)).toBeInTheDocument()
})

test('what follows the games is given the selected date and changes with it', () => {
  show({ compact: true, aside: <p>Aside</p>, below: (day) => <p data-testid="below">{day ?? 'unknown'}</p> })
  expect(screen.getByTestId('below')).toHaveTextContent('2026-11-11')
  fireEvent.click(screen.getByRole('button', { name: 'Next published slate' }))
  expect(screen.getByTestId('below')).toHaveTextContent('2026-11-12')
})
