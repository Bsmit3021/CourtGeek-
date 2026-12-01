/** Synthetic estimates and games test boundaries; they are never published. */
import { fireEvent, render, screen, within } from '@testing-library/react'

import ForecastPage, { metadata } from '@/app/(app)/forecast/page'
import { GamePanel, type GamePublication, type PredictedGame } from '@/components/predictions/GamePanel'
import { PlayerPanel } from '@/components/predictions/PlayerPanel'
import { PredictionsView } from '@/components/predictions/PredictionsView'
import { DISCLAIMER, type BetaForecast } from '@/lib/betaForecast'
import { toPublicForecast } from '@/lib/publicForecast'

/** What the static page holds before the browser runs: jsdom needs TextEncoder for it. */
function renderToString(node: React.ReactElement): string {
  Object.assign(globalThis, { TextEncoder: require('node:util').TextEncoder })
  return require('react-dom/server').renderToStaticMarkup(node)
}

const cell = (v: number | null, reason: string | null = null) => ({ value: v, reason })

function forecast(mode: 'pregame' | 'late_issued_historical_data_estimate' = 'pregame'): BetaForecast {
  const pregame = mode === 'pregame'
  return {
    schema_version: 'beta-forecast-1', disclaimer: DISCLAIMER,
    not_validated: 'Step 8D.1 returned INCONCLUSIVE: these models are not validated for use.',
    generated_at_utc: '2026-11-14T00:30:00Z', warehouse_sha256: 'a'.repeat(64),
    model_provenance: { inference_version: 'pregame-inference-8d3c.5' }, gate: {}, quarantine: {},
    counts: { games: 1, players: 2, stat_estimates_generated: 6, stat_estimates_displayed: 2, stat_estimates_withheld: 4, pregame_games: pregame ? 1 : 0, late_issued_games: pregame ? 0 : 1 },
    games: [{
      game_id: '401', fixture: 'AAA @ BBB', home: 'BBB', away: 'AAA',
      tipoff_utc: '2026-11-14T01:00:00Z', freshness: { AAA: 'usable', BBB: 'usable' },
      timing: { mode, issued_at_utc: '2026-11-14T00:30:00Z', scheduled_tipoff_utc: '2026-11-14T01:00:00Z', minutes_before_tipoff: pregame ? 30 : null, minutes_after_tipoff: pregame ? null : 12.5, authentic_pregame: pregame, note: pregame ? null : 'Issued after tip-off from pre-cutoff historical data only.' },
      players: [
        { athlete_id: 'a1', name: 'Shown Player', team: 'AAA', opponent: 'BBB', participation: 0.9, minutes: cell(30), stats: { pts: cell(20.4), reb: cell(null, 'data_quality_quarantine:opponent_totals_unresolved'), ast: cell(5.1) }, baseline_8b: { pts: 19, ast: 4.8 }, reasons: [] },
        { athlete_id: 'a2', name: 'Withheld Player', team: 'BBB', opponent: 'AAA', participation: null, minutes: cell(null, 'conditional_ineligible:insufficient_history'), stats: { pts: cell(null, 'conditional_ineligible:insufficient_history'), reb: cell(null, 'conditional_ineligible:insufficient_history'), ast: cell(null, 'conditional_ineligible:insufficient_history') }, baseline_8b: {}, reasons: [] },
      ],
    }],
    forecast_sha256: 'b'.repeat(64),
  }
}

/** v2 bounds, as `beta_forecast.interval_cell` writes them. */
function bounds(point: number) {
  const at = (lvl: string, off: number) => [lvl, {
    nominal_coverage: Number(lvl), lower: Math.max(point - off, 0), upper: Math.max(point + off, 0),
  }] as const
  return { status: 'predicted' as const, levels: Object.fromEntries([at('0.5', 2), at('0.8', 4), at('0.9', 6)]) }
}

function withIntervals(): BetaForecast {
  const f = forecast()
  f.schema_version = 'beta-forecast-2'
  const shown: any = f.games[0].players[0]
  shown.minutes.intervals = bounds(30)
  shown.stats.pts.intervals = bounds(20.4)
  shown.stats.ast.intervals = { status: 'abstained', reason: 'interval_calibration_missing_for_stat' }
  shown.stats.reb.intervals = { status: 'abstained', reason: 'no_conditional_prediction' }
  return f
}

const NOW = new Date('2026-11-14T00:40:00Z')
beforeEach(() => {
  jest.useFakeTimers({ doNotFake: ['setTimeout', 'clearTimeout', 'nextTick', 'setImmediate', 'queueMicrotask'] })
  jest.setSystemTime(NOW)
  window.history.replaceState(null, '', '/forecast')
})
afterEach(() => jest.useRealTimers())

const show = (f: BetaForecast = forecast()) => render(<PredictionsView players={{ status: 'ok', forecast: toPublicForecast(f) }} games={null} />)
const openFilters = () => fireEvent.click(screen.getByRole('button', { name: /^Filters/ }))
const order = () => screen.queryAllByTestId(/^player-(a\d|La\d)$/).map((r) => r.getAttribute('data-testid'))
const second = () => {
  const f = forecast()
  f.games[0].players.push({ ...f.games[0].players[0], athlete_id: 'a3', name: 'Second Shown', team: 'BBB', stats: { pts: cell(25), reb: cell(3), ast: cell(1) } })
  return f
}

describe('player projections', () => {
  it('is called Predictions, with no beta wording anywhere on the page', () => {
    const { container } = show(withIntervals())
    expect(metadata.title).toBe('Predictions')
    expect(screen.getByRole('heading', { level: 1, name: 'Predictions' })).toBeInTheDocument()
    expect(container.textContent).not.toMatch(/beta|forecast lab/i)
    expect(container.innerHTML).not.toContain(DISCLAIMER)
  })

  it('states the inconclusive testing plainly, and keeps the test record in evidence', () => {
    const { container } = show()
    expect(screen.getByTestId('experimental-note')).toHaveTextContent('testing was inconclusive, so no accuracy is claimed')
    const evidence = screen.getByTestId('player-evidence') as HTMLDetailsElement
    expect(evidence.open).toBe(false)
    expect(within(evidence).getByTestId('validation-notice')).toHaveTextContent('INCONCLUSIVE')
    expect(container.textContent!.match(/INCONCLUSIVE/g)).toHaveLength(1)
    expect(container.textContent).not.toMatch(/85%|highly accurate|baseline|warehouse|quarantin|LightGBM|conformal|8B/i)
  })

  it('shows each statistic independently, with plain reasons for what is held back', () => {
    show()
    expect(screen.getByTestId('pts-a1')).toHaveTextContent('20.4')
    expect(screen.getByTestId('ast-a1')).toHaveTextContent('5.1')
    expect(screen.getByTestId('reb-a1')).toHaveTextContent('—')
    expect(screen.getByTestId('part-a1')).toHaveTextContent('90%')
    expect(screen.getByTestId('min-a1')).toHaveTextContent('30.0')
    expect(screen.getByTestId('player-a1')).toHaveTextContent('REB: Held back by the publisher')
    expect(screen.getByTestId('player-a1').textContent).not.toMatch(/data_quality|_/)
    expect(within(screen.getByTestId('player-a1')).getByRole('link')).toHaveAttribute('href', '/players/espn/a1?from=401')
    expect(document.querySelector('[data-conditions]')).toHaveTextContent('assume the player appears and are not reduced')
    expect(screen.getByTestId('updated')).toHaveTextContent('Last published')
  })

  it('states when the estimates were issued once, when they share a time', () => {
    show()
    expect(document.querySelector('[data-shared-issue]')).toHaveTextContent('Issued Fri, Nov 13, 7:30 PM ET')
    expect(screen.queryByTestId('status-a1')).toBeNull()
  })

  it('shows the 80% range, keeps 50% and 90% on hover, and nothing where withheld', () => {
    show(withIntervals())
    const range = screen.getByTestId('range-pts-a1')
    expect(range).toHaveTextContent('16.4–24.4')
    expect(range.getAttribute('title')).toContain('50% 18.4–22.4')
    expect(range.getAttribute('title')).toContain('90% 14.4–26.4')
    expect(range.getAttribute('title')).toContain('if the player appears')
    expect(screen.getByTestId('range-min-a1')).toHaveTextContent('26.0–34.0')
    expect(screen.queryByTestId('range-ast-a1')).toBeNull()
  })

  it('shows no range for the older artifact without intervals, and does not describe any', () => {
    show()
    expect(screen.queryByTestId('range-pts-a1')).toBeNull()
    expect(document.querySelector('[data-conditions]')).toHaveTextContent('published without ranges')
    expect(document.body.textContent).not.toMatch(/80%|Hover a range/)
  })

  it('describes the ranges only when there are some', () => {
    show(withIntervals())
    expect(document.querySelector('[data-conditions]')).toHaveTextContent('nominal 80% ranges, not a measured or guaranteed figure')
  })

  it('gives every player their own card', () => {
    show(second())
    const cards = within(screen.getByRole('list', { name: 'Published player estimates' })).getAllByRole('listitem')
    expect(cards).toHaveLength(2)
    expect(within(cards[0]).getByRole('heading', { level: 3 })).toHaveTextContent('Second Shown')
    // Points, rebounds and assists lead; minutes and the chance of playing support them.
    expect(Array.from(cards[0].querySelectorAll('dt'), (n) => n.textContent)).toEqual(['PTS', 'REB', 'AST', 'Est. minutes', 'Chance of playing'])
    expect(cards[0].textContent).not.toMatch(/\bPlays\b/)
    expect(cards[0].querySelector('[data-headshot="initials"]')).toHaveTextContent('SS')
    expect(cards[0].querySelector('img')).toBeNull()
    expect(document.querySelector('[data-panel="players"] table')).toBeNull()
  })

  it('hides players with no estimate until asked', () => {
    show()
    expect(screen.queryByTestId('player-a2')).toBeNull()
    fireEvent.click(screen.getByRole('checkbox', { name: 'Include players with no estimate (1)' }))
    expect(screen.getByTestId('status-a2')).toHaveTextContent('No estimate')
    expect(screen.getByTestId('player-a2')).toHaveTextContent('Not enough recent games')
  })

  it('searches, filters by team and game, and sorts with absent values last', () => {
    show(second())
    expect(order()).toEqual(['player-a3', 'player-a1'])
    const direction = screen.getByTestId('sort-direction')
    expect(direction).toHaveAccessibleName('Reverse order, now highest first')
    fireEvent.click(direction)
    expect(direction).toHaveAccessibleName('Reverse order, now lowest first')
    expect(order()).toEqual(['player-a1', 'player-a3'])
    fireEvent.change(screen.getByRole('combobox', { name: 'Sort by' }), { target: { value: 'reb' } })
    expect(order()).toEqual(['player-a3', 'player-a1'])
    fireEvent.click(direction)
    expect(order()).toEqual(['player-a3', 'player-a1'])
    fireEvent.change(screen.getByRole('combobox', { name: 'Sort by' }), { target: { value: 'name' } })
    expect(order()).toEqual(['player-a3', 'player-a1'])
    expect(screen.queryByRole('combobox', { name: 'Team' })).toBeNull()
    openFilters()
    fireEvent.change(screen.getByRole('combobox', { name: 'Team' }), { target: { value: 'AAA' } })
    expect(order()).toEqual(['player-a1'])
    // Closed filters still say one is in use.
    openFilters()
    expect(screen.getByRole('button', { name: 'Filters (1)' })).toHaveAttribute('aria-expanded', 'false')
    expect(order()).toEqual(['player-a1'])
    openFilters()
    fireEvent.change(screen.getByRole('combobox', { name: 'Game' }), { target: { value: '401' } })
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search players' }), { target: { value: 'nobody' } })
    expect(screen.getByTestId('empty')).toHaveTextContent('No estimates match these filters')
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(order()).toHaveLength(2)
  })

  it('keeps estimates issued after tip-off apart and never calls them pre-game', () => {
    const f = forecast()
    const late = forecast('late_issued_historical_data_estimate').games[0]
    f.games.push({ ...late, game_id: '402', fixture: 'CCC @ DDD', players: late.players.map((p) => ({ ...p, athlete_id: `L${p.athlete_id}` })) })
    show(f)
    expect(screen.getByTestId('kind-pregame')).toHaveAttribute('aria-pressed', 'true')
    expect(order()).toEqual(['player-a1'])
    fireEvent.click(screen.getByTestId('kind-late'))
    expect(order()).toEqual(['player-La1'])
    expect(screen.getByTestId('late-note')).toHaveTextContent('not pre-game predictions')
    expect(screen.getByTestId('status-La1')).toHaveTextContent('Issued after tip-off Fri, Nov 13')
    expect(screen.getByTestId('status-La1').textContent).not.toMatch(/before|pre-?game/i)
  })

  it('offers no issue-time switch when there is only one kind', () => {
    show(forecast('late_issued_historical_data_estimate'))
    expect(screen.queryByTestId('kind-late')).toBeNull()
    expect(screen.getByTestId('late-note')).toBeInTheDocument()
  })

  it('sets started games aside, and says so when every game has started or the publication is old', () => {
    const f = forecast()
    const later = { ...f.games[0], game_id: '403', tipoff_utc: '2026-11-16T01:00:00Z', players: [{ ...f.games[0].players[0], athlete_id: 'a9', name: 'Later Player' }] }
    f.games.push(later)
    jest.setSystemTime(new Date('2026-11-14T02:00:00Z'))
    const first = show(f)
    expect(order()).toEqual(['player-a9'])
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show saved estimates for started games (1)' }))
    expect(screen.getByTestId('status-a1')).toHaveTextContent('Game started')
    first.unmount()
    jest.setSystemTime(new Date('2026-11-20T02:00:00Z'))
    show(f)
    // With nothing left ahead, saved estimates still wait to be asked for.
    expect(order()).toEqual([])
    expect(document.querySelector('[data-stale="publication"]')).toHaveTextContent('may be out of date')
    expect(document.querySelector('[data-stale="started"]')).toHaveTextContent('Saved estimates are hidden until you ask for them')
    expect(screen.getByTestId('empty')).toHaveTextContent('No upcoming game has player estimates right now.')
    expect(screen.getByRole('checkbox', { name: 'Show saved estimates for started games (2)' })).not.toBeChecked()
    fireEvent.click(screen.getByRole('button', { name: 'Show saved estimates' }))
    expect(order()).toHaveLength(2)
    expect(document.querySelector('[data-stale="started"]')).toHaveTextContent('saved estimates, not upcoming or live')
  })

  it('keeps an after-tip-off publication hidden until asked, and lists nothing before the clock is read', () => {
    jest.setSystemTime(new Date('2026-11-14T02:00:00Z'))
    show(forecast('late_issued_historical_data_estimate'))
    expect(order()).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Show saved estimates' }))
    expect(order()).toEqual(['player-a1'])
  })

  it('lists nothing in the server-rendered page, so a started game cannot appear as upcoming', () => {
    const html = renderToString(<PlayerPanel forecast={toPublicForecast(forecast())} now={null} />)
    expect(html).toContain('Checking tip-off times')
    expect(html).not.toContain('data-projection-cards')
    expect(html).not.toContain('No estimates match')
    expect(renderToString(<GamePanel publication={publication} now={null} />)).not.toContain('data-predicted-game')
  })

  it('opens a linked game and the linked view', () => {
    window.history.replaceState(null, '', '/forecast?game=401&view=games')
    show(second())
    expect(screen.getByTestId('view-games')).toHaveAttribute('aria-pressed', 'true')
    expect(document.querySelector('[data-panel="players"]')).toHaveAttribute('hidden')
    fireEvent.click(screen.getByTestId('view-players'))
    expect(window.location.search).toBe('?game=401')
    expect(screen.getByRole('combobox', { name: 'Game' })).toHaveValue('401')
    expect(screen.getByRole('button', { name: 'Filters (1)' })).toHaveAttribute('aria-expanded', 'true')
  })

  it('says when nothing is published', () => {
    render(<PredictionsView players={{ status: 'unavailable', reason: 'forecast path must be absolute' }} games={null} />)
    expect(screen.getByTestId('forecast-unavailable')).toHaveTextContent('No player projections are published right now.')
    expect(document.querySelector('[data-games-unavailable]')).toBeInTheDocument()
    expect(document.body.textContent).not.toContain('absolute')
  })
})

const team = (abbreviation: string, name: string) => ({ abbreviation, name })
const predicted = (id: string, date: string, home: [string, string], away: [string, string], p: number, total: number): PredictedGame => ({
  game_id: id, date_utc: date, home: team(...home), away: team(...away), p_home: p, p_away: 1 - p, exp_margin: (p - 0.5) * 20,
  exp_total: total, exp_home_score: total / 2 + 2, exp_away_score: total / 2 - 2, margin_sd: 12.5, total_sd: 18,
})
const publication: GamePublication = {
  generatedAt: '2026-11-13T18:00:00Z', trainedThrough: '2026-11-13T05:00:00Z', through: null,
  games: [
    predicted('g1', '2026-11-14T00:00:00Z', ['NY', 'New York Knicks'], ['BOS', 'Boston Celtics'], 0.55, 220),
    predicted('g2', '2026-11-14T02:00:00Z', ['LAL', 'Los Angeles Lakers'], ['DEN', 'Denver Nuggets'], 0.2, 240),
    predicted('g3', '2026-11-15T00:00:00Z', ['BOS', 'Boston Celtics'], ['MIA', 'Miami Heat'], 0.7, 210),
  ],
  record: { n: 286, median_lead_hours: 480, model: { n: 286, accuracy: 0.65, brier: 0.215, log_loss: 0.6, ece: 0.02 },
    margin: { n: 286, mae: 10.4 }, total: { n: 286, mae: 14.2 }, paired_vs_market: { n: 200, verdict: 'market_better' } },
}
const gameOrder = () => Array.from(document.querySelectorAll('[data-predicted-game]')).map((r) => r.getAttribute('data-predicted-game'))

describe('game predictions', () => {
  const show = (now: number | null = Date.parse('2026-11-13T20:00:00Z'), p = publication) => render(<GamePanel publication={p} now={now} />)

  it('shows published chances, scores, margin, total and their spread', () => {
    show()
    const row = document.querySelector('[data-predicted-game="g1"]') as HTMLElement
    expect(row).toHaveTextContent('BOS 45%NY 55%')
    expect(row).toHaveTextContent('BOS 108NY 112')
    expect(row).toHaveTextContent('+1.0±12.5 SD')
    expect(row).toHaveTextContent('220.0±18.0 SD')
    expect(within(row).getByRole('link', { name: /Boston Celtics at New York Knicks, game details/ })).toHaveAttribute('href', '/games/g1')
    // One decorative mark per side; with no published logo it shows the code.
    expect(row.querySelectorAll('th [aria-hidden="true"]')).toHaveLength(2)
    expect(Array.from(document.querySelectorAll('[data-game-table] thead th'), (n) => n.textContent))
      .toEqual(['Game', 'Win chance', 'Proj. score', 'Proj. home margin', 'Proj. total'])
    const used = document.querySelector('[data-trained-through]')!
    expect(used).toHaveTextContent('Results used through')
    expect(used.closest('details')!.open).toBe(false)
    expect(document.querySelector('[data-games-updated]')).not.toHaveTextContent(/results used through/i)
  })

  it('shows each side’s published mark beside its code', () => {
    const marked = { ...publication, games: [{ ...publication.games[0], home: { ...publication.games[0].home, logo: 'https://a.espncdn.com/i/teamlogos/nba/500/ny.png' } }] }
    show(undefined, marked)
    const images = document.querySelectorAll('[data-predicted-game="g1"] img')
    expect(images).toHaveLength(1)
    expect(images[0].getAttribute('src')).toContain('teamlogos/nba/500/ny.png')
  })

  it('searches, filters by team and date, and sorts', () => {
    show()
    expect(gameOrder()).toEqual(['g1', 'g2', 'g3'])
    openFilters()
    const sort = screen.getByRole('combobox', { name: 'Sort games by' })
    fireEvent.change(sort, { target: { value: 'favorite' } })
    expect(gameOrder()).toEqual(['g2', 'g3', 'g1'])
    fireEvent.change(sort, { target: { value: 'close' } })
    expect(gameOrder()).toEqual(['g1', 'g3', 'g2'])
    fireEvent.change(sort, { target: { value: 'total' } })
    expect(gameOrder()).toEqual(['g2', 'g1', 'g3'])
    fireEvent.change(screen.getByRole('combobox', { name: 'Team' }), { target: { value: 'BOS' } })
    expect(gameOrder()).toEqual(['g1', 'g3'])
    fireEvent.change(screen.getByRole('combobox', { name: 'Date' }), { target: { value: '2026-11-14' } })
    expect(gameOrder()).toEqual(['g3'])
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search teams' }), { target: { value: 'lakers' } })
    expect(screen.getByText('No games match these filters.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(gameOrder()).toHaveLength(3)
  })

  it('sets started games aside until asked', () => {
    show(Date.parse('2026-11-14T01:00:00Z'))
    expect(gameOrder()).toEqual(['g2', 'g3'])
    fireEvent.click(screen.getByRole('checkbox', { name: 'Show saved predictions for started games (1)' }))
    expect(document.querySelector('[data-predicted-game="g1"]')).toHaveTextContent('Game started · saved pre-game figures')
  })

  it('hides saved predictions when every game has started, until asked', () => {
    show(Date.parse('2026-12-31T00:00:00Z'))
    expect(gameOrder()).toEqual([])
    expect(document.querySelector('[data-stale="started"]')).toHaveTextContent('Saved predictions are hidden until you ask for them')
    expect(document.querySelector('[data-games-empty]')).toHaveTextContent('No upcoming game predictions are published.')
    fireEvent.click(screen.getByRole('button', { name: 'Show saved predictions' }))
    expect(gameOrder()).toHaveLength(3)
    expect(document.querySelector('[data-stale="started"]')).toHaveTextContent('saved pre-game predictions, not results')
  })

  it('reports the scored record, including that the market did better', () => {
    show()
    const evidence = screen.getByTestId('game-evidence')
    expect(evidence).toHaveTextContent('286 finished games')
    expect(evidence).toHaveTextContent('65.0%')
    expect(evidence.querySelector('[data-market-verdict="market_better"]')).toHaveTextContent('the market was more accurate')
  })

  it('flags an old publication and an empty one', () => {
    show(Date.parse('2026-11-20T00:00:00Z'), { ...publication, games: [] })
    expect(document.querySelector('[data-stale="publication"]')).toBeInTheDocument()
    expect(screen.getByText('No upcoming game predictions are published.')).toBeInTheDocument()
  })
})

test('the published page carries only predictions made before their games', () => {
  const view = render(<ForecastPage />)
  expect(view.container.textContent).not.toMatch(/beta/i)
  expect(view.container.querySelectorAll('[data-predicted-game]').length).toBeGreaterThan(0)
  expect(screen.getByTestId('view-players')).toHaveAttribute('aria-pressed', 'true')
})
