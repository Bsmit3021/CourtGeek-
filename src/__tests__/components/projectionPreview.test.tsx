/** Synthetic estimates test boundaries; they are never published. */
import { render, screen, within } from '@testing-library/react'

import { ProjectionPreview } from '@/components/today/ProjectionPreview'
import { LATE, PREGAME, type Cell, type PublicForecast, type PublicPlayer } from '@/lib/betaForecastSchema'
import { PREVIEW_LIMIT, previewGames, previewRows } from '@/lib/projectionPreview'

const cell = (value: number | null): Cell => ({ value, reason: value === null ? 'opponent_history_stale' : null })
const player = (id: string, pts: number | null): PublicPlayer => ({ athlete_id: id, name: `Player ${id}`, team: 'AAA', opponent: 'BBB',
  participation: 0.9, minutes: cell(30), stats: { pts: cell(pts), reb: cell(5), ast: cell(4) }, reasons: [] })
const game = (id: string, tipoff: string, players: PublicPlayer[], mode: typeof PREGAME | typeof LATE = PREGAME) => ({
  game_id: id, fixture: 'AAA @ BBB', home: 'BBB', away: 'AAA', tipoff_utc: tipoff,
  timing: { mode, issued_at_utc: '2026-11-14T00:00:00Z', note: null }, players })
const forecast: PublicForecast = { generated_at_utc: '2026-11-14T00:00:00Z', not_validated: 'INCONCLUSIVE', games: [
  game('early', '2026-11-14T01:00:00Z', [player('e', 40)]),
  game('next', '2026-11-14T05:00:00Z', [...Array.from({ length: 8 }, (_, i) => player(`n${i}`, 10 + i)), player('none', null)]),
  game('late', '2026-11-14T05:00:00Z', [player('l', 50)], LATE),
] }
const ids = (now: string | null) => previewRows(previewGames(forecast), now === null ? null : Date.parse(now)).map((r) => r.player.athlete_id)

afterEach(() => jest.useRealTimers())

test('selects published points leaders in games still ahead, unchanged and never late issues', () => {
  expect(ids('2026-11-14T00:30:00Z')).toEqual(['e', 'n7', 'n6', 'n5', 'n4', 'n3'])
  expect(ids('2026-11-14T02:00:00Z')).toEqual(['n7', 'n6', 'n5', 'n4', 'n3', 'n2'])
  expect(ids('2026-11-14T06:00:00Z')).toEqual([])
  expect(previewGames(forecast).map((g) => g.players.length)).toEqual([1, PREVIEW_LIMIT])
  expect(previewGames(forecast)[1].players[0]).toBe(forecast.games[1].players[7])
})

test('shows PTS, REB, AST and minutes with the limits and a way to all predictions', () => {
  jest.useFakeTimers({ doNotFake: ['setTimeout', 'clearTimeout', 'nextTick', 'setImmediate', 'queueMicrotask'] })
  jest.setSystemTime(new Date('2026-11-14T02:00:00Z'))
  render(<ProjectionPreview games={previewGames(forecast)} generatedAt={forecast.generated_at_utc} />)
  const first = within(screen.getByRole('list', { name: 'Player projection preview' })).getAllByRole('listitem')[0]
  for (const text of ['Player n7', 'Est. minutes30.0', 'PTS17.0', 'REB5.0', 'AST4.0', 'Chance of playing90%', 'Issued']) expect(first).toHaveTextContent(text)
  expect(screen.getByRole('link', { name: 'All predictions →' })).toHaveAttribute('href', '/forecast')
  expect(document.querySelector('[data-projection-preview]')).toHaveTextContent('testing was inconclusive')
  expect(document.querySelector('[data-conditions]')).toHaveTextContent('assume the player appears')
  expect(document.querySelector('[data-stale="publication"]')).toBeNull()
})

test('says when nothing upcoming is published, without inventing a card', () => {
  render(<ProjectionPreview games={[]} generatedAt={null} />)
  expect(screen.getByRole('status')).toHaveTextContent('No player projections for upcoming games are published right now.')
  expect(screen.queryByRole('list')).toBeNull()
  expect(screen.getByRole('link', { name: 'All predictions →' })).toBeInTheDocument()
})
