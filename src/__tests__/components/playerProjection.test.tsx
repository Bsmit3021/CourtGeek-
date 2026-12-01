/** Synthetic estimates test boundaries; they are never published. */
import { render, screen } from '@testing-library/react'
import { PlayerProjection } from '@/components/players/PlayerProjection'
import type { Cell, PublicForecast, PublicPlayer } from '@/lib/betaForecastSchema'
import { selectPlayerProjection, withheldReason } from '@/lib/playerProjection'
import { loadPublicForecast } from '@/lib/publicForecast'

const bound = (lower: number, upper: number) => ({ nominal_coverage: 0.8, lower, upper })
const cell = (value: number | null, reason: string | null = null): Cell => ({ value, reason,
  ...(value === null ? {} : { intervals: { status: 'predicted' as const, levels: { '0.5': bound(value - 1, value + 1), '0.8': bound(value - 4, value + 4), '0.9': bound(value - 6, value + 6) } } }) })
const player = (over: Partial<PublicPlayer> = {}): PublicPlayer => ({
  athlete_id: '1', name: 'QA Guard', team: 'ORL', opponent: 'WSH', participation: 0.9825,
  minutes: cell(36.45), stats: { pts: cell(26.43), reb: cell(6.89), ast: cell(8.18) }, reasons: [], ...over,
})
const game = (id: string, tipoff: string, players: PublicPlayer[], mode: 'pregame' | 'late_issued_historical_data_estimate' = 'pregame') => ({
  game_id: id, fixture: 'ORL @ WSH', home: 'WSH', away: 'ORL', tipoff_utc: tipoff,
  timing: { mode, issued_at_utc: '2026-11-28T17:49:13Z', note: null }, players,
})
const result = (games: PublicForecast['games'], generated = '2026-11-29T18:13:06Z') =>
  ({ status: 'ok' as const, forecast: { generated_at_utc: generated, not_validated: 'INCONCLUSIVE', games } })
const NOW = new Date('2026-11-29T20:00:00Z')
const show = (view: ReturnType<typeof selectPlayerProjection>) => render(<PlayerProjection view={view} />)
const tile = (id: string) => document.querySelector(`[data-projection="${id}"]`)!

test('picks the earliest game still ahead, otherwise the latest one listed', () => {
  const games = [game('past', '2026-11-28T22:00:00Z', [player()]), game('later', '2026-12-02T00:00:00Z', [player()]), game('next', '2026-11-30T00:00:00Z', [player()])]
  expect(selectPlayerProjection(result(games), '1', NOW)).toMatchObject({ status: 'upcoming', game: { game_id: 'next' }, outdated: false })
  expect(selectPlayerProjection(result(games.slice(0, 1)), '1', NOW)).toMatchObject({ status: 'started', game: { game_id: 'past' } })
  expect(selectPlayerProjection(result(games), '404', NOW)).toEqual({ status: 'unavailable', reason: 'not_listed' })
  expect(selectPlayerProjection({ status: 'unavailable', reason: 'x' }, '1', NOW)).toEqual({ status: 'unavailable', reason: 'not_published' })
})

test('every estimate keeps its meaning and conditioning', () => {
  show(selectPlayerProjection(result([game('next', '2026-11-30T00:00:00Z', [player()])]), '1', NOW))
  expect(screen.getByText('Estimate, not a result')).toBeInTheDocument()
  expect(tile('play')).toHaveTextContent('Chance of playing98%Estimated')
  expect(tile('min')).toHaveTextContent('Expected minutes36.5Median, if playing')
  expect(tile('pts')).toHaveTextContent('Points26.4If playing')
  expect(tile('reb')).toHaveTextContent('Rebounds6.9If playing')
  expect(tile('ast')).toHaveTextContent('Assists8.2If playing')
  const section = document.querySelector('section')!
  expect(section).toHaveTextContent('assume the player appears and are not reduced for the chance of sitting out')
  expect(section).toHaveTextContent('testing was inconclusive, so no verified probability or accuracy figure is claimed')
  expect(section).toHaveTextContent('Issued before tip-off')
  expect(section.textContent).not.toMatch(/beta|lightgbm|calibrat|8D\.|quantile/i)
  expect(screen.queryByRole('status')).toBeNull()
})

test('a withheld value is a dash with its reason, never zero', () => {
  const withheld = player({ participation: null, minutes: cell(null, 'conditional_ineligible:insufficient_history'),
    stats: { pts: cell(null, 'opponent_history_stale'), reb: cell(0), ast: cell(null, 'something_new') },
    reasons: ['participation_ineligible:feature_history_gap'] })
  show(selectPlayerProjection(result([game('next', '2026-11-30T00:00:00Z', [withheld])]), '1', NOW))
  expect(tile('play')).toHaveTextContent('—Gap in recent game records')
  expect(tile('min')).toHaveTextContent('—Not enough recent games')
  expect(tile('pts')).toHaveTextContent('—Opponent data is out of date')
  expect(tile('reb')).toHaveTextContent('0.0If playing')
  expect(tile('ast')).toHaveTextContent('—Held back by the publisher')
  expect(withheldReason(null)).toBe('Not published')
})

test('a started game, an old publication and a late issue are each said', () => {
  show(selectPlayerProjection(result([game('past', '2026-11-27T00:00:00Z', [player()], 'late_issued_historical_data_estimate')], '2026-11-26T12:00:00Z'), '1', NOW))
  expect(screen.getByRole('heading', { name: 'Pre-game estimates' })).toBeInTheDocument()
  expect(document.querySelector('[data-stale="started"]')).toHaveTextContent('already tipped off')
  expect(document.querySelector('[data-stale="publication"]')).toHaveTextContent('may be out of date')
  expect(document.querySelector('section')).toHaveTextContent('Issued after tip-off from earlier data only')
})

test.each([
  [{ status: 'unavailable', reason: 'not_published' }, 'No estimates are published right now.'],
  [{ status: 'unavailable', reason: 'not_listed' }, 'No estimate is published for this player.'],
] as const)('unavailable: %o', (view, message) => {
  show(view)
  expect(screen.getByRole('status')).toHaveTextContent(message)
  expect(screen.getByRole('status')).toHaveTextContent('generally appear within 14 hours of tip-off, subject to successful publication')
  expect(document.querySelector('[data-projection]')).toBeNull()
})

test('the published forecast feeds the view', () => {
  const published = loadPublicForecast()
  if (published.status !== 'ok') throw new Error(published.reason)
  const first = published.forecast.games[0]
  const view = selectPlayerProjection(published, first.players[0].athlete_id, new Date(Date.parse(first.tipoff_utc) - 3_600_000))
  expect(view.status).toBe('upcoming')
})

test('a started game keeps its saved estimates closed until asked, and an upcoming one shows them', () => {
  show(selectPlayerProjection(result([game('past', '2026-11-27T00:00:00Z', [player()])]), '1', NOW))
  const asked = screen.getByText('Show saved pre-game estimates').closest('details')!
  expect(asked).not.toHaveAttribute('open')
  expect(asked.querySelector('[data-projection="pts"]')).toBeInTheDocument()
})

test('an upcoming game needs no asking', () => {
  show(selectPlayerProjection(result([game('next', '2026-11-30T00:00:00Z', [player()])]), '1', NOW))
  expect(screen.queryByText('Show saved pre-game estimates')).toBeNull()
  expect(document.querySelector('[data-projection="pts"]')!.closest('details')).toBeNull()
})
