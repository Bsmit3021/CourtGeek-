import { fireEvent, render, screen } from '@testing-library/react'
import { PropObservation, type PropObservationProps } from '@/components/players/PropObservation'
import { average, defaultLine, hitRate, type PropGame } from '@/lib/propObservation'
import { selectPlayerOdds, type PlayerOdds } from '@/lib/courtgeekPlayerProps'

const g = (i: number, pts: number | null, ast: number | null = 2, reb: number | null = 5): PropGame => ({
  gameId: `g${i}`, dateUtc: `2026-10-${String(10 + i).padStart(2, '0')}T00:00:00Z`, opponent: 'BOS', minutes: 30, pts, reb, ast,
})

describe('prop observation maths', () => {
  test('genuine zeroes count, missing values do not, and an exact line is a push', () => {
    expect(hitRate([0, 10, 12, null, 20], 10)).toEqual({ over: 2, under: 1, push: 1, sample: 4, missing: 1, rate: 0.5 })
    expect(hitRate([null], 10).rate).toBeNull()
    expect(average([0, null, 10])).toBe(5)
    expect(average([null])).toBeNull()
  })
  test('the starting line is the L10 average to the nearest half', () => {
    expect(defaultLine([10, 11, 12])).toBe(11)
    expect(defaultLine([null])).toBe(0.5)
  })
})

// Twelve games, oldest first: the last ten are 1..10 points except a null.
const games = [g(1, 50), g(2, 50), g(3, 1), g(4, 2), g(5, 3), g(6, 4), g(7, 5), g(8, 6), g(9, null), g(10, 8), g(11, 9), g(12, 10)]
const base = (over: Partial<PropObservationProps> = {}): PropObservationProps => ({
  games, dnpGames: 1, opponent: { abbreviation: 'BOS', name: 'Boston Celtics' }, h2h: [g(20, 30)], h2hMeetings: 3, ...over,
})
const bars = (c: HTMLElement) => c.querySelectorAll('[data-result]')

test('offers only PTS, REB, AST and L3, L5, L10', () => {
  render(<PropObservation {...base()} />)
  expect(screen.getAllByRole('tab').map((t) => t.textContent)).toEqual(['PTS', 'REB', 'AST'])
  expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual(['L3', 'L5', 'L10'])
})

test('each timeframe redraws the chart and recounts average, hit rate and sample', () => {
  const view = render(<PropObservation {...base()} />)
  fireEvent.change(screen.getByLabelText('Your line'), { target: { value: '8' } })
  const sample = view.container.querySelector('[data-hit-sample]')!
  expect(bars(view.container)).toHaveLength(10)
  expect(sample).toHaveTextContent('2 over · 6 under · 1 push · n = 9 · 1 without a published value')
  expect(screen.getByText('L10 average').nextSibling).toHaveTextContent('5.3')

  fireEvent.click(screen.getByRole('button', { name: 'L5' }))
  expect(bars(view.container)).toHaveLength(5)
  expect(sample).toHaveTextContent('2 over · 1 under · 1 push · n = 4 · 1 without a published value')
  expect(screen.getByText('L5 average').nextSibling).toHaveTextContent('8.3')

  fireEvent.click(screen.getByRole('button', { name: 'L3' }))
  expect(bars(view.container)).toHaveLength(3)
  expect(sample).toHaveTextContent('2 over · 0 under · 1 push · n = 3')
  expect(view.container.querySelectorAll('[data-result="push"]')).toHaveLength(1)
  expect(screen.getByText('Hit rate · L3').nextSibling).toHaveTextContent('67%')

  // Moving the line recolours the same bars and recounts immediately.
  fireEvent.change(screen.getByLabelText('Your line'), { target: { value: '20' } })
  expect(view.container.querySelectorAll('[data-result="under"]')).toHaveLength(3)
  expect(sample).toHaveTextContent('0 over · 3 under · 0 push · n = 3')
  expect(view.container.querySelector('[data-line]')).toBeInTheDocument()
  expect(screen.getByText('Line 20')).toBeInTheDocument()
})

test('a short history shows only the games it has and says so', () => {
  const view = render(<PropObservation {...base({ games: games.slice(-2) })} />)
  expect(bars(view.container)).toHaveLength(2)
  expect(view.container.querySelector('[data-hit-sample]')).toHaveTextContent('n = 2 · only 2 published games available · 1 DNP excluded')
  fireEvent.click(screen.getByRole('button', { name: 'L3' }))
  expect(bars(view.container)).toHaveLength(2)
  expect(view.container.querySelector('[data-hit-sample]')).toHaveTextContent('only 2 published games available')
})

test('no games and unavailable meetings are stated; opponent context stays', () => {
  const view = render(<PropObservation {...base()} />)
  expect(screen.getByText('vs BOS').parentElement).toHaveTextContent('latest 1 of 3 meetings')
  view.rerender(<PropObservation {...base({ h2h: null })} />)
  expect(screen.getByText('vs BOS').parentElement).toHaveTextContent('meetings unavailable')
  view.rerender(<PropObservation {...base({ games: [] })} />)
  expect(screen.getByRole('status')).toHaveTextContent('No completed games published')
})

// Shape recorded from the published artifact (build_player_props.py).
const artifact = {
  schema_version: 1, generated_at: '2026-11-07T11:21:24Z', status: 'ok',
  games: [{ game_id: '401909939', commence_time: '2026-11-08T00:40:00Z', home: 'ATL', away: 'BKN' }],
  players: { '2490149': [
    { game_id: '401909939', market: 'player_points', bookmaker: 'FanDuel', line: 13.5, over: -128, under: -104, last_update: '2026-11-07T11:21:16Z' },
    { game_id: '401909939', market: 'player_points', bookmaker: 'DraftKings', line: 7, over: 110, under: -140, last_update: '2026-11-07T11:20:00Z' },
    { game_id: '401909939', market: 'player_assists', bookmaker: 'FanDuel', line: 3.5, over: -102, under: -130, last_update: '2026-11-07T11:21:16Z' },
  ] },
}
const NOW = new Date('2026-11-07T12:00:00Z')

describe('sportsbook odds reader', () => {
  test('maps markets to props, keeps paired prices verbatim, and labels staleness', () => {
    const odds = selectPlayerOdds(artifact, '2490149', NOW)
    expect(odds).toMatchObject({ status: 'available', matchup: 'BKN @ ATL', stale: false })
    if (odds.status !== 'available') throw new Error()
    expect(odds.lines.filter((l) => l.prop === 'pts').map((l) => [l.bookmaker, l.line, l.over, l.under]))
      .toEqual([['DraftKings', 7, 110, -140], ['FanDuel', 13.5, -128, -104]])
    expect(selectPlayerOdds(artifact, '2490149', new Date('2026-11-07T20:00:00Z'))).toMatchObject({ stale: true })
  })
  test('missing file, unknown player, tipped-off game and quota stops are unavailable', () => {
    expect(selectPlayerOdds(null, '1', NOW)).toMatchObject({ status: 'unavailable', reason: 'not_published' })
    expect(selectPlayerOdds(artifact, '999', NOW)).toMatchObject({ reason: 'no_upcoming_market' })
    expect(selectPlayerOdds(artifact, '2490149', new Date('2026-11-08T01:00:00Z'))).toMatchObject({ reason: 'no_upcoming_market' })
    expect(selectPlayerOdds({ ...artifact, status: 'quota_exhausted', players: {} }, '2490149', NOW)).toMatchObject({ reason: 'quota_exhausted' })
  })
})

test('choosing a sportsbook line redraws the chart and hit rates; the custom line still works', () => {
  const odds = selectPlayerOdds(artifact, '2490149', NOW) as PlayerOdds
  const view = render(<PropObservation {...base({ odds })} />)
  const sample = view.container.querySelector('[data-hit-sample]')!
  expect(screen.getByRole('region', { name: 'PTS sportsbook lines' })).toHaveTextContent('-128')
  fireEvent.click(screen.getByRole('button', { name: 'Use DraftKings PTS line 7' }))
  expect(screen.getByLabelText('DraftKings line')).toHaveValue(7)
  expect(screen.getByText('Line 7')).toBeInTheDocument()
  expect(view.container.querySelector('[data-line-source]')).toHaveTextContent('DraftKings sportsbook line')
  expect(sample).toHaveTextContent('3 over · 6 under · 0 push · n = 9')
  expect(screen.getByRole('button', { name: 'Use DraftKings PTS line 7' })).toHaveAttribute('aria-pressed', 'true')

  fireEvent.click(screen.getByRole('button', { name: 'L3' }))
  expect(sample).toHaveTextContent('3 over · 0 under · 0 push · n = 3')

  fireEvent.change(screen.getByLabelText('DraftKings line'), { target: { value: '9' } })
  expect(screen.getByLabelText('Your line')).toHaveValue(9)
  expect(view.container.querySelector('[data-line-source]')).toHaveTextContent('your custom line')

  fireEvent.click(screen.getByRole('tab', { name: 'REB' }))
  expect(view.container.querySelector('[data-sportsbook-lines]')).toHaveTextContent('No sportsbook lists a REB line')
})

test('unavailable odds say why and leave the observations intact', () => {
  render(<PropObservation {...base({ odds: { status: 'unavailable', reason: 'quota_exhausted', generatedAt: null } })} />)
  expect(screen.getByText(/request limit was reached/)).toBeInTheDocument()
  expect(screen.getAllByRole('button').filter((b) => /^L\d/.test(b.textContent ?? '')).map((b) => b.textContent)).toEqual(['L3', 'L5', 'L10'])
})
