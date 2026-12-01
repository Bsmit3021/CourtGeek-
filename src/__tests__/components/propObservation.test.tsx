/** Synthetic games test boundaries; they are never published coverage. */
import { fireEvent, render, screen, within } from '@testing-library/react'
import { periodLabel, PropObservation, type PropObservationProps } from '@/components/players/PropObservation'
import { average, defaultLine, hitRate, summarize, type PropGame } from '@/lib/propObservation'
import { analyzeHistory, signedChange } from '@/lib/playerTrends'
import { selectPlayerOdds, type PlayerOdds } from '@/lib/courtgeekPlayerProps'

// 7:00 PM Eastern on October (10 + i), so the UTC date is a day later.
const g = (i: number, pts: number | null, extra: Partial<PropGame> = {}): PropGame => ({
  gameId: `g${i}`, dateUtc: new Date(Date.UTC(2026, 9, 10 + i, 23, 0)).toISOString(), opponent: 'BOS', home: true,
  minutes: 30, pts, reb: 5, ast: 2, ...extra,
})

describe('history maths', () => {
  test('genuine zeroes count, missing values do not, and an exact line is a push', () => {
    expect(hitRate([0, 10, 12, null, 20], 10)).toEqual({ over: 2, under: 1, push: 1, sample: 4, missing: 1, rate: 0.5 })
    expect(hitRate([null], 10).rate).toBeNull()
    expect(average([0, null, 10])).toBe(5)
    expect(average([null])).toBeNull()
  })
  test('average, highest, lowest and sample come from published values only', () => {
    expect(summarize([0, null, 10, 5])).toEqual({ average: 5, highest: 10, lowest: 0, sample: 3, missing: 1 })
    expect(summarize([null, null])).toEqual({ average: null, highest: null, lowest: null, sample: 0, missing: 2 })
    expect(summarize([])).toEqual({ average: null, highest: null, lowest: null, sample: 0, missing: 0 })
  })
  test('the starting line is the average of the games shown, to the nearest half', () => {
    expect(defaultLine([10, 11, 12])).toBe(11)
    expect(defaultLine([null])).toBe(0.5)
  })
  test('a cut window is never described as the whole season', () => {
    expect(periodLabel(20, 21)).toBe('Latest 20 of 21 appearances this season')
    expect(periodLabel(12, 12)).toBe('All 12 appearances this season')
    expect(periodLabel(1, 1)).toBe('The only appearance this season')
    expect(periodLabel(0, 0)).toBe('No completed appearances this season')
  })
})

// Twenty-two games: the two oldest are outliers that must not be shown.
const many = Array.from({ length: 22 }, (_, i) => g(i + 1, i < 2 ? 90 : i - 1))
const base = (over: Partial<PropObservationProps> = {}): PropObservationProps => ({
  games: many, completed: 25, windowMax: 20, dnpGames: 1, opponent: { abbreviation: 'BOS', name: 'Boston Celtics' },
  h2h: [g(30, 30)], h2hMeetings: 3, ...over,
})
const bars = () => Array.from(document.querySelectorAll<HTMLButtonElement>('[data-bar]'))
const rows = () => Array.from(document.querySelectorAll('[data-game-row]'))
const summary = () => Array.from(document.querySelectorAll('[data-history-summary] dd')).map(n => n.textContent)
const text = (selector: string) => document.querySelector(selector)!.textContent
const change = () => document.querySelector('[data-performance-change]')!

test('the view always shows the latest ten, with no range picker', () => {
  render(<PropObservation {...base()} />)
  expect(screen.getByRole('heading', { level: 2, name: 'Game history' })).toBeInTheDocument()
  expect(screen.queryByRole('group', { name: 'Games shown' })).toBeNull()
  expect(screen.queryByRole('button', { name: /Last (10|20)/ })).toBeNull()
  expect(screen.queryByText('Actual results')).toBeNull()
  expect(text('[data-history-period]')).toBe('Latest 10 of 25 appearances this season. 1 did-not-play game is excluded.')
  expect(bars()).toHaveLength(10)
  expect(rows()).toHaveLength(10)
  // Average, highest and lowest only. No sample tile.
  expect(Array.from(document.querySelectorAll('[data-history-summary] dt')).map(n => n.textContent)).toEqual(['Avg', 'High', 'Low'])
  expect(summary()).toEqual(['15.5', '20', '11'])
  expect(document.querySelector('[data-history-sample]')).toBeNull()
  const log = document.querySelector('[data-game-log]') as HTMLDetailsElement
  expect(log.open).toBe(false)
  expect(log.querySelector('summary')).toHaveTextContent('Game log · 10 games')
  expect(document.body.textContent).not.toMatch(/season average|FG%|shooting/i)
  // Newest first in the table; oldest first in the chart; Eastern dates.
  expect(rows()[0]).toHaveAttribute('data-game-row', 'g22')
  expect(bars()[0]).toHaveAttribute('data-bar', 'g13')
  expect(within(rows()[0] as HTMLElement).getByRole('link', { name: /box score, Nov 1, 2026/ })).toHaveAttribute('href', '/games/g22#player-box-scores')
  expect(rows()[0]).toHaveTextContent('11/1vs BOS302052')
})

test('selecting Points, Rebounds or Assists redraws the chart and summary', () => {
  render(<PropObservation {...base({ games: [g(1, 10, { reb: 2, ast: 8 }), g(2, 20, { reb: 4, ast: 0, home: false })] })} />)
  const pick = (name: string) => fireEvent.click(screen.getByRole('button', { name }))
  expect(screen.getByRole('button', { name: 'Points' })).toHaveAttribute('aria-pressed', 'true')
  expect(summary()).toEqual(['15.0', '20', '10'])
  pick('Rebounds')
  expect(summary()).toEqual(['3.0', '4', '2'])
  pick('Assists')
  expect(summary()).toEqual(['4.0', '8', '0'])
  expect(bars()[1]).toHaveAccessibleName('Oct 12, 2026 @ BOS: 0 assists')
})

test('the bars are one tab stop and move with arrows, Home, End and click', () => {
  // The chart shows the latest ten: bar 9 is the newest game, which scored 20.
  render(<PropObservation {...base()} />)
  const stops = () => bars().filter(b => b.tabIndex === 0)
  expect(stops()).toEqual([bars()[9]])
  expect(text('[data-selected-readout]')).toBe('Nov 1, 2026 vs BOS · 20 points · 30 min')
  bars()[9].focus()
  fireEvent.keyDown(bars()[9], { key: 'ArrowLeft' })
  expect(bars()[8]).toHaveFocus()
  expect(stops()).toEqual([bars()[8]])
  expect(text('[data-selected-readout]')).toContain('19 points')
  fireEvent.keyDown(bars()[8], { key: 'Home' })
  expect(bars()[0]).toHaveFocus()
  fireEvent.keyDown(bars()[0], { key: 'ArrowLeft' })
  expect(bars()[0]).toHaveFocus()
  fireEvent.keyDown(bars()[0], { key: 'End' })
  expect(bars()[9]).toHaveFocus()
  fireEvent.click(bars()[4])
  expect(bars()[4]).toHaveAttribute('aria-pressed', 'true')
  expect(text('[data-selected-readout]')).toContain('15 points')
})

test('a short history shows only what exists', () => {
  render(<PropObservation {...base({ games: many.slice(-2), completed: 2, dnpGames: 0 })} />)
  expect(text('[data-history-period]')).toBe('All 2 appearances this season.')
  expect(bars()).toHaveLength(2)
  expect(rows()).toHaveLength(2)
})

test('a ten-game publication is shown as ten, with no note about a wider window', () => {
  render(<PropObservation {...base({ games: many.slice(-10), completed: 25, windowMax: 10, dnpGames: 0 })} />)
  expect(text('[data-history-period]')).toBe('Latest 10 of 25 appearances this season.')
  expect(bars()).toHaveLength(10)
})

test('a missing value is a dash and a stub, a published zero is a zero', () => {
  render(<PropObservation {...base({ games: [g(1, null, { minutes: null, opponent: null }), g(2, 0)], completed: 2 })} />)
  expect(summary()).toEqual(['0.0', '0', '0'])
  expect(bars()[0]).toHaveAccessibleName('Oct 11, 2026 opponent unavailable: not published')
  expect(rows()[1]).toHaveTextContent('10/11——')
  fireEvent.click(bars()[0])
  expect(text('[data-selected-readout]')).toBe('Oct 11, 2026 opponent unavailable · Points not published · minutes not published')
})

test('a player with no appearances gets a statement, not an empty chart', () => {
  render(<PropObservation {...base({ games: [], completed: 0, dnpGames: 2 })} />)
  expect(text('[data-history-period]')).toBe('No completed appearances this season. 2 did-not-play games are excluded.')
  expect(screen.getByRole('status')).toHaveTextContent('No completed games published')
  expect(screen.queryByRole('table')).toBeNull()
  expect(bars()).toHaveLength(0)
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
const open = () => fireEvent.click(screen.getByRole('button', { name: 'Compare with a line' }))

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

const ten = [50, 1, 2, 3, 4, 5, 6, null, 8, 9, 10].slice(1).map((v, i) => g(i + 1, v))

test('line comparison is closed until asked for, then counts the games shown', () => {
  render(<PropObservation {...base({ games: ten, completed: 10 })} />)
  expect(document.querySelector('[data-line-comparison]')).toBeNull()
  expect(document.querySelector('[data-line]')).toBeNull()
  expect(bars()[0]).not.toHaveAttribute('data-result')
  open()
  expect(screen.getByRole('button', { name: 'Hide line comparison' })).toHaveAttribute('aria-expanded', 'true')
  fireEvent.change(screen.getByLabelText('Your line'), { target: { value: '8' } })
  expect(text('[data-hit-sample]')).toBe('2 over · 6 under · 1 push · n = 9 · 1 without a published value')
  expect(screen.getByText('Games over').parentElement).toHaveTextContent('22%2 of 9 past games')
  expect(screen.getByText('Average vs BOS').parentElement).toHaveTextContent('30.0latest 1 of 3 meetings')
  // A shape and a word beside the colour, on the bar and in the table.
  expect(bars().map(b => b.getAttribute('data-result'))).toEqual(['under', 'under', 'under', 'under', 'under', 'under', 'missing', 'push', 'over', 'over'])
  expect(bars()[9]).toHaveAccessibleName(/10 points, over 8$/)
  expect(rows()[0]).toHaveTextContent('▲over 10')
  expect(document.querySelector('[data-line]')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Hide line comparison' }))
  expect(bars()[9]).not.toHaveAttribute('data-result')
})

test('choosing a sportsbook line recounts; the custom line still works', () => {
  const odds = selectPlayerOdds(artifact, '2490149', NOW) as PlayerOdds
  render(<PropObservation {...base({ games: ten, completed: 10, odds })} />)
  open()
  expect(screen.getByRole('region', { name: 'PTS sportsbook lines' })).toHaveTextContent('-128')
  fireEvent.click(screen.getByRole('button', { name: 'Use DraftKings PTS line 7' }))
  expect(screen.getByLabelText('DraftKings line')).toHaveValue(7)
  expect(text('[data-line-source]')).toBe('Chart line: DraftKings sportsbook line')
  expect(text('[data-hit-sample]')).toContain('3 over · 6 under · 0 push · n = 9')
  expect(screen.getByRole('button', { name: 'Use DraftKings PTS line 7' })).toHaveAttribute('aria-pressed', 'true')
  fireEvent.change(screen.getByLabelText('DraftKings line'), { target: { value: '9' } })
  expect(screen.getByLabelText('Your line')).toHaveValue(9)
  expect(text('[data-line-source]')).toContain('your custom line')
  fireEvent.click(screen.getByRole('button', { name: 'Rebounds' }))
  expect(document.querySelector('[data-sportsbook-lines]')).toHaveTextContent('No sportsbook lists a REB line')
})

test('unavailable odds say why and unavailable meetings are stated', () => {
  render(<PropObservation {...base({ h2h: null, odds: { status: 'unavailable', reason: 'quota_exhausted', generatedAt: null } })} />)
  open()
  expect(screen.getByText(/request limit was reached/)).toBeInTheDocument()
  expect(screen.getByText('Average vs BOS').parentElement).toHaveTextContent('meetings unavailable')
})

test('step buttons give small bars an equivalent control, and stop at each end', () => {
  render(<PropObservation {...base()} />)
  const previous = screen.getByRole('button', { name: 'Previous game' })
  const next = screen.getByRole('button', { name: 'Next game' })
  const selected = () => bars().findIndex((bar) => bar.getAttribute('aria-pressed') === 'true')
  expect(selected()).toBe(9)
  expect(next).toBeDisabled()
  fireEvent.click(previous)
  expect(selected()).toBe(8)
  fireEvent.click(next)
  expect(selected()).toBe(9)
  for (let i = 0; i < 9; i += 1) fireEvent.click(previous)
  expect(selected()).toBe(0)
  expect(previous).toBeDisabled()
})

describe('the latest ten, and the change above the chart', () => {
  // Twenty games, oldest first. The older ten are high, the newer ten low, with
  // one missing value and one published zero among the newer ones.
  const season = Array.from({ length: 20 }, (_, i) => {
    const older = i < 10
    return g(i + 1, older ? 30 + i : i === 12 ? null : i === 15 ? 0 : i, { reb: older ? 12 : i === 12 ? null : 4, ast: older ? 9 : i === 15 ? 0 : 3 })
  })
  const latestTen = season.slice(-10)

  test.each([['Points', 'pts'], ['Rebounds', 'reb'], ['Assists', 'ast']] as const)('%s summary and bars cover the latest ten', (name, key) => {
    render(<PropObservation {...base({ games: season, completed: 20, dnpGames: 3 })} />)
    fireEvent.click(screen.getByRole('button', { name }))
    const s = summarize(latestTen.map((game) => game[key]))
    expect(summary()).toEqual([s.average!.toFixed(1), String(s.highest), String(s.lowest)])
    expect(bars().map((b) => b.getAttribute('data-bar'))).toEqual(latestTen.map((game) => game.gameId))
    expect(rows().map((r) => r.getAttribute('data-game-row'))).toEqual(latestTen.map((game) => game.gameId).reverse())
    expect(bars().map((b) => b.getAttribute('aria-label')!.split(': ')[1])).toEqual(
      latestTen.map((game) => (game[key] === null ? 'not published' : `${game[key]} ${name.toLowerCase()}`)))
    expect(text('[data-history-period]')).toContain('3 did-not-play games are excluded.')
  })

  // The trend rule needs every value present in its window, so these use a complete run.
  const complete = Array.from({ length: 20 }, (_, i) => g(i + 1, i < 10 ? 30 + i : i, { reb: i < 10 ? 12 : 4 }))
  // The calculation the chart must agree with, asserted to be a real result.
  const calculated = (games: PropGame[], stat: 'pts' | 'reb' | 'ast') => {
    const trend = analyzeHistory(games)[stat]
    if (trend.status === 'insufficient') throw new Error(`expected a calculated trend for ${stat}`)
    return trend
  }

  test('the change above the chart is the existing trend calculation, signed', () => {
    render(<PropObservation {...base({ games: complete, completed: 20, dnpGames: 0 })} />)
    const trend = calculated(complete, 'pts')
    expect(trend.status).not.toBe('insufficient')
    expect(change()).toHaveTextContent(signedChange(trend.change))
    expect(change()).toHaveTextContent(`vs previous ${trend.window}`)
    expect(change()).toHaveAttribute('aria-label', `Points change ${signedChange(trend.change)} against the previous ${trend.window} games`)
  })

  test('the change updates with the statistic shown', () => {
    render(<PropObservation {...base({ games: complete, completed: 20, dnpGames: 0 })} />)
    fireEvent.click(screen.getByRole('button', { name: 'Rebounds' }))
    const trend = calculated(complete, 'reb')
    expect(change()).toHaveAttribute('data-performance-change', 'reb')
    expect(change()).toHaveTextContent(signedChange(trend.change))
  })

  test('a rise is green, a fall is red, and no change is neutral', () => {
    const rising = Array.from({ length: 20 }, (_, i) => g(i + 1, i < 10 ? 10 : 20))
    const { unmount } = render(<PropObservation {...base({ games: rising, completed: 20, dnpGames: 0 })} />)
    expect(change().querySelector('span')).toHaveClass('text-[var(--accent-primary)]')
    unmount()
    const falling = Array.from({ length: 20 }, (_, i) => g(i + 1, i < 10 ? 20 : 10))
    const second = render(<PropObservation {...base({ games: falling, completed: 20, dnpGames: 0 })} />)
    expect(change().querySelector('span')).toHaveClass('text-[var(--accent-loss)]')
    second.unmount()
    const flat = Array.from({ length: 20 }, (_, i) => g(i + 1, 15))
    render(<PropObservation {...base({ games: flat, completed: 20, dnpGames: 0 })} />)
    expect(change().querySelector('span')).toHaveTextContent('0.0')
    expect(change().querySelector('span')).toHaveClass('text-[var(--text-secondary)]')
  })

  test('insufficient history shows a dash, never a fabricated change', () => {
    render(<PropObservation {...base({ games: season.slice(-7), completed: 7, dnpGames: 0 })} />)
    expect(change()).toHaveTextContent('—')
    expect(change()).toHaveAttribute('aria-label', 'Points change not calculated')
    expect(change().textContent).not.toMatch(/[+−]\d/)
  })

  test('the line comparison counts the latest ten, from a starting line of its own', () => {
    render(<PropObservation {...base({ games: season, completed: 20 })} />)
    open()
    const line = () => (screen.getByLabelText('Your line') as HTMLInputElement).valueAsNumber
    expect(line()).toBe(defaultLine(latestTen.map((game) => game.pts)))
    expect(text('[data-hit-sample]')).toContain('n = 9 · 1 without a published value')
    fireEvent.change(screen.getByLabelText('Your line'), { target: { value: '25' } })
    expect(text('[data-hit-sample]')).toBe('0 over · 9 under · 0 push · n = 9 · 1 without a published value')
  })

  test.each([[7, 'All 7 appearances this season.'], [14, 'Latest 10 of 14 appearances this season.']])('%i games are never padded', (count, label) => {
    render(<PropObservation {...base({ games: season.slice(-count), completed: count, dnpGames: 0 })} />)
    expect(bars()).toHaveLength(Math.min(count, 10))
    expect(rows()).toHaveLength(Math.min(count, 10))
    expect(text('[data-history-period]')).toBe(label)
  })
})
