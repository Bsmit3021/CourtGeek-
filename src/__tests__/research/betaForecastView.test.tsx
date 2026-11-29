import { fireEvent, render, screen, within } from '@testing-library/react'

import { BetaForecastSection } from '@/components/research/BetaForecast'
import { DISCLAIMER, type BetaForecast } from '@/lib/betaForecast'
import { recentAverage } from '@/components/research/BetaForecast'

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

describe('BetaForecastSection', () => {
  it('leads with the beta disclaimer and makes no accuracy claim', () => {
    const { container } = render(<BetaForecastSection forecast={forecast()} />)
    fireEvent.click(screen.getByTestId('view-table'))
    expect(screen.getByTestId('beta-banner')).toHaveTextContent(DISCLAIMER)
    expect(container.textContent).toMatch(/INCONCLUSIVE/)
    expect(container.textContent).not.toMatch(/85%|highly accurate|calibrated probability of/i)
  })

  it('shows each statistic independently and does not suppress unaffected ones', () => {
    render(<BetaForecastSection forecast={forecast()} />)
    fireEvent.click(screen.getByTestId('view-table'))
    expect(screen.getByTestId('pts-a1')).toHaveTextContent('20.4')
    expect(screen.getByTestId('ast-a1')).toHaveTextContent('5.1')
    expect(screen.getByTestId('reb-a1')).toHaveTextContent('—')
    expect(screen.getByTestId('reb-a1')).toHaveAttribute('title', 'data_quality_quarantine:opponent_totals_unresolved')
    expect(screen.getByTestId('player-a1')).toHaveTextContent('90%')
  })

  it('labels a pregame issuance honestly', () => {
    render(<BetaForecastSection forecast={forecast()} />)
    fireEvent.click(screen.getByTestId('view-table'))
    expect(screen.getByTestId('status-a1')).toHaveTextContent('Pregame')
  })

  it('never calls a post-tipoff estimate a pregame or live forecast', () => {
    const { container } = render(<BetaForecastSection forecast={forecast('late_issued_historical_data_estimate')} />)
    fireEvent.click(screen.getByTestId('view-table'))
    fireEvent.click(screen.getByTestId('view-table'))
    expect(screen.getByTestId('kind-late')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('late-note')).toHaveTextContent('not pregame forecasts')
    expect(screen.getByTestId('status-a1')).toHaveTextContent('Late-issued')
    expect(screen.getByTestId('status-a1').textContent).not.toMatch(/pregame/i)
    expect(container.textContent).not.toMatch(/live forecast/i)
  })

  it('reports eligible and withheld counts', () => {
    render(<BetaForecastSection forecast={forecast()} />)
    fireEvent.click(screen.getByTestId('view-table'))
    expect(screen.getByTestId('card-eligible')).toHaveTextContent('2 / 6')
    expect(screen.getByTestId('card-eligible')).toHaveTextContent('4 withheld')
    expect(screen.getByTestId('card-freshness')).toHaveTextContent('1 pregame')
  })

  it('hides fully withheld players until asked, then labels them', () => {
    render(<BetaForecastSection forecast={forecast()} />)
    fireEvent.click(screen.getByTestId('view-table'))
    expect(screen.queryByTestId('player-a2')).toBeNull()
    fireEvent.click(screen.getByRole('checkbox'))
    expect(screen.getByTestId('status-a2')).toHaveTextContent('Withheld')
  })

  it('filters by player and team and sorts with absent values last', () => {
    const f = forecast()
    f.games[0].players.push({ ...f.games[0].players[0], athlete_id: 'a3', name: 'Second Shown', team: 'BBB', stats: { pts: cell(25), reb: cell(3), ast: cell(1) } })
    render(<BetaForecastSection forecast={f} />)
    fireEvent.click(screen.getByTestId('view-table'))
    const order = () => screen.getAllByTestId(/^player-/).map((r) => r.getAttribute('data-testid'))
    expect(order()).toEqual(['player-a3', 'player-a1'])
    fireEvent.click(screen.getByTestId('sort-pts'))
    expect(order()).toEqual(['player-a1', 'player-a3'])
    fireEvent.click(screen.getByTestId('sort-reb'))
    expect(order()).toEqual(['player-a3', 'player-a1'])
    fireEvent.change(screen.getByLabelText('Team'), { target: { value: 'AAA' } })
    expect(order()).toEqual(['player-a1'])
    fireEvent.change(screen.getByLabelText('Player'), { target: { value: 'nobody' } })
    expect(screen.getByTestId('empty')).toBeInTheDocument()
  })

  it('shows pregame forecasts first and keeps late-issued estimates on their own tab', () => {
    const f = forecast()
    const late = forecast('late_issued_historical_data_estimate').games[0]
    f.games.push({ ...late, game_id: '402', fixture: 'CCC @ DDD', players: late.players.map((p) => ({ ...p, athlete_id: `L${p.athlete_id}` })) })
    render(<BetaForecastSection forecast={f} />)
    fireEvent.click(screen.getByTestId('view-table'))
    expect(screen.getByTestId('kind-pregame')).toHaveAttribute('aria-pressed', 'true')
    expect(screen.getByTestId('player-a1')).toBeInTheDocument()
    expect(screen.queryByTestId('player-La1')).toBeNull()
    fireEvent.click(screen.getByTestId('kind-late'))
    expect(screen.queryByTestId('player-a1')).toBeNull()
    expect(screen.getByTestId('status-La1')).toHaveTextContent('Late-issued')
  })

  it('opens on cards whose values match the table exactly', () => {
    render(<BetaForecastSection forecast={forecast()} />)
    expect(screen.getByTestId('view-cards')).toHaveAttribute('aria-pressed', 'true')
    const card = { pts: screen.getByTestId('card-pts-a1').textContent, ast: screen.getByTestId('card-ast-a1').textContent,
      min: screen.getByTestId('card-min-a1').textContent, part: screen.getByTestId('card-part-a1').textContent }
    expect(screen.getByTestId('card-reb-a1')).toHaveTextContent('—')
    expect(screen.getByTestId('card-status-a1')).toHaveTextContent('Pregame')
    fireEvent.click(screen.getByTestId('view-table'))
    expect(screen.getByTestId('pts-a1').textContent).toBe(card.pts)
    expect(screen.getByTestId('ast-a1').textContent).toBe(card.ast)
    expect(screen.getByTestId('min-a1').textContent).toBe(card.min)
    expect(screen.getByTestId('player-a1')).toHaveTextContent(card.part!)
  })

  it('features the selected statistic and shows its reason when withheld', () => {
    render(<BetaForecastSection forecast={forecast()} />)
    fireEvent.change(screen.getByLabelText('Statistic'), { target: { value: 'reb' } })
    expect(screen.getByTestId('card-trend-a1')).toHaveTextContent('Withheld: data_quality_quarantine:opponent_totals_unresolved')
    expect(screen.getByTestId('card-pts-a1')).toHaveTextContent('20.4')
  })

  it('compares with observed games before tip-off only, and says when there are none', () => {
    const history = { a1: [
      { date_utc: '2026-11-10T00:00:00Z', minutes: 30, pts: 10, reb: 1, ast: 1 },
      { date_utc: '2026-11-12T00:00:00Z', minutes: 30, pts: 20, reb: 1, ast: 1 },
      { date_utc: '2026-11-14T01:00:00Z', minutes: 30, pts: 99, reb: 1, ast: 1 },
    ] }
    render(<BetaForecastSection forecast={forecast()} history={history} />)
    expect(screen.getByTestId('card-trend-a1')).toHaveTextContent('Last 2 games avg 15.0 PTS (observed)')
    expect(recentAverage([], 'pts', '2026-11-14T01:00:00Z')).toBeNull()
  })

  it('keeps cards and table in the same filtered, sorted order', () => {
    const f = forecast()
    f.games[0].players.push({ ...f.games[0].players[0], athlete_id: 'a3', name: 'Second Shown', team: 'BBB', stats: { pts: cell(25), reb: cell(3), ast: cell(1) } })
    render(<BetaForecastSection forecast={f} />)
    const cards = () => screen.getAllByTestId(/^card-a\d$/).map((c) => c.getAttribute('data-testid'))
    expect(cards()).toEqual(['card-a3', 'card-a1'])
    fireEvent.change(screen.getByLabelText('Team'), { target: { value: 'AAA' } })
    expect(cards()).toEqual(['card-a1'])
  })
})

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

describe('prediction intervals in the player breakdown', () => {
  const open = (f: BetaForecast) => {
    render(<BetaForecastSection forecast={f} />)
    fireEvent.click(screen.getByTestId('view-cards'))
  }

  it('shows all three nominal levels for a statistic that has them', () => {
    open(withIntervals())
    const range = screen.getByTestId('card-range-pts-a1')
    expect(range).toHaveTextContent('50% 18.4–22.4')
    expect(range).toHaveTextContent('80% 16.4–24.4')
    expect(range).toHaveTextContent('90% 14.4–26.4')
  })

  it('shows expected minutes with its own range, beside the point estimate', () => {
    open(withIntervals())
    expect(screen.getByTestId('card-min-a1')).toHaveTextContent('30.0')
    expect(screen.getByTestId('card-range-min-a1')).toHaveTextContent('50% 28.0–32.0')
  })

  it('keeps the point estimates and the baseline comparison alongside the ranges', () => {
    open(withIntervals())
    expect(screen.getByTestId('card-pts-a1')).toHaveTextContent('20.4')
    expect(screen.getByTestId('card-ast-a1')).toHaveTextContent('5.1')
    expect(screen.getByTestId('card-a1').textContent).toMatch(/Baseline model PTS/)
    expect(screen.getByTestId('card-a1').textContent).toMatch(/19\.0/)
  })

  it('says why a statistic has no range rather than inventing one', () => {
    open(withIntervals())
    const range = screen.getByTestId('card-range-ast-a1')
    expect(range).toHaveTextContent('—')
    expect(range).toHaveAttribute('title', 'interval_calibration_missing_for_stat')
  })

  it('labels the ranges as nominal research estimates, not accuracy', () => {
    open(withIntervals())
    const note = screen.getByTestId('card-range-note-a1')
    expect(note).toHaveTextContent('nominal 50/80/90% coverage, not guaranteed accuracy')
    expect(note).toHaveTextContent('INCONCLUSIVE')
    expect(note).toHaveTextContent('conditional on the player appearing')
  })

  it('shows no range row at all for a v1 artifact', () => {
    open(forecast())
    expect(screen.queryByTestId('card-range-pts-a1')).toBeNull()
    expect(screen.queryByTestId('card-range-min-a1')).toBeNull()
    expect(screen.queryByTestId('card-range-note-a1')).toBeNull()
  })

  it('shows no range note for a player whose every bound was withheld', () => {
    open(withIntervals())
    expect(screen.queryByTestId('card-range-note-a2')).toBeNull()
  })
})

