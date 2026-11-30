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
  // The corrected note is shown as published, with nothing left to dispute.
  expect(view.container).toHaveTextContent(getMatchups()!.note)
  expect(view.container).not.toHaveTextContent(/neutral-court|rest-neutral|does not match these figures/i)
  expect(view.container).toHaveTextContent(/Win chance · built/)
  expect(view.container.textContent).not.toMatch(/ordered pairings|\bbeta\b/i)
})

test('the committed build states home advantage, and its figures carry it', () => {
  const { note, matchups: pairs } = getMatchups()!
  expect(note).toContain('home-court advantage')
  expect(note).not.toMatch(/neutral/i)
  const probability = new Map(pairs.map(m => [`${m.home}|${m.away}`, m.p_home]))
  expect(pairs).toHaveLength(870)
  expect(pairs.every(m => m.p_home + probability.get(`${m.away}|${m.home}`)! > 1)).toBe(true)
})

// Fixed ratings, so these do not depend on which artifacts are committed.
const matching = () => {
  const matchups = getMatchups()!
  const ratings = jest.requireActual('@/lib/artifacts').getPowerRatings()
  return { ...ratings, season: matchups.season, teams: ratings.teams.map((t: { abbreviation: string }) => ({ ...t, elo: matchups.elo[t.abbreviation] })) }
}
const built = () => Date.parse(getMatchups()!.generated_at)
const page = (ratings: unknown, now: number) => {
  jest.mocked(getPowerRatings).mockReturnValueOnce(ratings as ReturnType<typeof getPowerRatings>)
  jest.spyOn(Date, 'now').mockReturnValue(now)
  return render(<PredictPage />)
}
afterEach(() => jest.restoreAllMocks())

test('a build on the current ratings is not flagged while it is recent', () => {
  const view = page(matching(), built() + 3_600_000)
  expect(view.container.querySelector('[data-stale]')).toBeNull()
})

test('a build older than 36 hours warns beside the figures even if ratings have not moved', () => {
  const view = page(matching(), built() + 37 * 3_600_000)
  expect(view.container.querySelector('[data-stale="matchups"]')).toBeNull()
  expect(view.container.querySelector('[data-stale="figures"]')).toHaveTextContent('Built more than 36 hours ago')
})

test.each([
  ['one rating has moved', (r: any) => ({ ...r, teams: r.teams.map((t: any, i: number) => (i ? t : { ...t, elo: t.elo + 0.1 })) })],
  ['the season differs', (r: any) => ({ ...r, season: r.season + 1 })],
  ['ratings are unavailable', () => null],
])('when %s the figures are marked as not current, at the top and beside them', (_, change) => {
  const view = page(change(matching()), built() + 3_600_000)
  expect(view.container.querySelector('[data-stale="matchups"]')).toHaveTextContent('Do not read them as current predictions.')
  expect(view.container.querySelector('[data-stale="figures"]')).toHaveTextContent('Out of date. Not a current prediction.')
})
