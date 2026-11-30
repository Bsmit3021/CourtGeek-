import { render, screen } from '@testing-library/react'
import PredictPage from '@/app/(app)/predict/page'
import { getPowerRatings } from '@/lib/artifacts'
import { getMatchups } from '@/lib/history'

jest.mock('@/lib/artifacts', () => ({ ...jest.requireActual('@/lib/artifacts'),
  getPowerRatings: jest.fn(jest.requireActual('@/lib/artifacts').getPowerRatings) }))
jest.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams('home=NY&away=BOS') }))

test('labels the matchup as hypothetical, links both teams, and states what the figures assume', () => {
  const view = render(<PredictPage />)
  expect(screen.getByRole('heading', { level: 1, name: 'Head to head' })).toBeInTheDocument()
  expect(view.container).toHaveTextContent('This is not a scheduled game.')
  expect(screen.getByRole('link', { name: /New York Knicks/ })).toHaveAttribute('href', '/teams/NY')
  expect(screen.getByRole('link', { name: /Boston Celtics/ })).toHaveAttribute('href', '/teams/BOS')
  expect(view.container).toHaveTextContent('home-court advantage')
  // The published note is kept, with its mismatch said beside it.
  expect(view.container).toHaveTextContent(getMatchups()!.note)
  expect(view.container).toHaveTextContent('does not match these figures')
  expect(view.container.textContent).not.toMatch(/ordered pairings|\bbeta\b/i)
})

// The correction above is only right while the published pairs carry home advantage.
test('the published pairings favour the home side, so they are not neutral-court', () => {
  const pairs = getMatchups()!.matchups
  const probability = new Map(pairs.map(m => [`${m.home}|${m.away}`, m.p_home]))
  expect(pairs.every(m => m.p_home + probability.get(`${m.away}|${m.home}`)! > 1)).toBe(true)
})

test.each([
  ['weeks behind the current ratings', 30, true],
  ['within a week of them', 6, false],
])('a build %s is flagged only when old', (_, days, warned) => {
  const ratings = jest.requireActual('@/lib/artifacts').getPowerRatings()
  const generated_at = new Date(Date.parse(getMatchups()!.generated_at) + (days as number) * 86_400_000).toISOString()
  jest.mocked(getPowerRatings).mockReturnValueOnce({ ...ratings, generated_at })
  const view = render(<PredictPage />)
  expect(!!view.container.querySelector('[data-stale="matchups"]')).toBe(warned)
})
