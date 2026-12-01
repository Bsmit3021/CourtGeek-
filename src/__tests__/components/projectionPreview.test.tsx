/** Synthetic estimates test boundaries; they are never published. */
import { render, screen, within } from '@testing-library/react'

import { ProjectionPreview } from '@/components/today/ProjectionPreview'
import { LATE, PREGAME, type Cell, type PublicForecast, type PublicPlayer } from '@/lib/betaForecastSchema'
import { PREVIEW_LIMIT, previewGames, previewRows } from '@/lib/projectionPreview'

/** What the static page holds before the browser runs: jsdom needs TextEncoder for it. */
function renderToString(node: React.ReactElement): string {
  Object.assign(globalThis, { TextEncoder: require('node:util').TextEncoder })
  return require('react-dom/server').renderToStaticMarkup(node)
}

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
  // With no clock nothing can be called upcoming.
  expect(ids(null)).toEqual([])
  const on = (day: string) => previewRows(previewGames(forecast), Date.parse('2026-11-14T00:30:00Z'), day).map((r) => r.player.athlete_id)
  // 01:00Z is the evening of Nov 13 in the East; 05:00Z is Nov 14.
  expect(on('2026-11-13')).toEqual(['e'])
  expect(on('2026-11-14')).toEqual(['n7', 'n6', 'n5', 'n4', 'n3', 'n2'])
  expect(on('2026-11-15')).toEqual([])
  expect(previewGames(forecast).map((g) => g.players.length)).toEqual([1, PREVIEW_LIMIT])
  expect(previewGames(forecast)[1].players[0]).toBe(forecast.games[1].players[7])
})

test('shows PTS, REB, AST and minutes with the limits and a way to all predictions', () => {
  jest.useFakeTimers({ doNotFake: ['setTimeout', 'clearTimeout', 'nextTick', 'setImmediate', 'queueMicrotask'] })
  jest.setSystemTime(new Date('2026-11-14T02:00:00Z'))
  render(<ProjectionPreview games={previewGames(forecast)} generatedAt={forecast.generated_at_utc} />)
  const first = within(screen.getByRole('list', { name: 'Player projection preview' })).getAllByRole('listitem')[0]
  for (const text of ['Player n7', 'Est. minutes30.0', 'PTS17.0', 'REB5.0', 'AST4.0', 'Chance of playing90%']) expect(first).toHaveTextContent(text)
  expect(document.querySelector('[data-shared-issue]')).toHaveTextContent('Issued')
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

test('follows the selected date and says why a date has no cards', () => {
  jest.useFakeTimers({ doNotFake: ['setTimeout', 'clearTimeout', 'nextTick', 'setImmediate', 'queueMicrotask'] })
  jest.setSystemTime(new Date('2026-11-14T02:00:00Z'))
  const at = (day: string | null) => <ProjectionPreview games={previewGames(forecast)} generatedAt={forecast.generated_at_utc} day={day} />
  const view = render(at('2026-11-14'))
  expect(screen.getByRole('list', { name: 'Player projection preview' })).toHaveTextContent('Player n7')
  expect(view.container).toHaveTextContent('Highest projected points for Saturday, November 14')
  view.rerender(at('2026-11-13'))
  expect(screen.queryByRole('list')).toBeNull()
  expect(screen.getByRole('status')).toHaveTextContent('Every game with player projections for Friday, November 13 has started.')
  view.rerender(at('2026-11-20'))
  expect(screen.getByRole('status')).toHaveTextContent('No player projections for Friday, November 20 are published right now.')
  view.rerender(at(null))
  expect(screen.getByRole('status')).toHaveTextContent('Checking tip-off times')
})

test('the server-rendered preview lists no game', () => {
  const html = renderToString(<ProjectionPreview games={previewGames(forecast)} generatedAt={forecast.generated_at_utc} />)
  expect(html).toContain('Checking tip-off times')
  expect(html).not.toContain('data-projection-cards')
})
