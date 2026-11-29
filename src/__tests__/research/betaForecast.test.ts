/** @jest-environment node */
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'

import { DISCLAIMER, PUBLISHED_PATH, loadBetaForecast, parseBetaForecast, type BetaForecast } from '@/lib/betaForecast'

const ROOT = path.resolve(__dirname, '../../..')

function synthetic(): BetaForecast {
  const cell = (v: number | null, reason: string | null = null) => ({ value: v, reason })
  return {
    schema_version: 'beta-forecast-1', disclaimer: DISCLAIMER,
    not_validated: 'Step 8D.1 returned INCONCLUSIVE: these models are not validated for use.',
    generated_at_utc: '2026-11-14T00:30:00Z', warehouse_sha256: 'a'.repeat(64),
    model_provenance: { inference_version: 'test' }, gate: { permitted: true }, quarantine: {},
    counts: { games: 1, players: 1, stat_estimates_generated: 3, stat_estimates_displayed: 2, stat_estimates_withheld: 1, pregame_games: 1, late_issued_games: 0 },
    games: [{
      game_id: '401', fixture: 'AAA @ BBB', home: 'BBB', away: 'AAA',
      tipoff_utc: '2026-11-14T01:00:00Z', freshness: { AAA: 'usable', BBB: 'usable' },
      timing: { mode: 'pregame', issued_at_utc: '2026-11-14T00:30:00Z', scheduled_tipoff_utc: '2026-11-14T01:00:00Z', minutes_before_tipoff: 30, minutes_after_tipoff: null, authentic_pregame: true, note: null },
      players: [{
        athlete_id: 'a1', name: 'Synthetic One', team: 'AAA', opponent: 'BBB', participation: 0.9,
        minutes: cell(30), stats: { pts: cell(20), reb: cell(5), ast: cell(null, 'data_quality_quarantine:x') },
        baseline_8b: { pts: 19 }, reasons: [],
      }],
    }],
    forecast_sha256: 'b'.repeat(64),
  }
}

/** v2: the same artifact with the frozen 8D.2 bounds attached. */
function withIntervals(): BetaForecast {
  const f = synthetic()
  f.schema_version = 'beta-forecast-2'
  f.interval_notice = 'Research estimates with nominal coverage only, not guaranteed accuracy.'
  const p: any = f.games[0].players[0]
  p.minutes.intervals = bounds(30)
  p.stats.pts.intervals = bounds(20)
  p.stats.reb.intervals = bounds(5)
  p.stats.ast.intervals = { status: 'abstained', reason: 'no_conditional_prediction' }
  return f
}

function bounds(point: number) {
  const at = (lvl: string, off: number) => [lvl, {
    nominal_coverage: Number(lvl), lower: Math.max(point - off, 0), upper: Math.max(point + off, 0),
  }] as const
  return { status: 'predicted' as const, levels: Object.fromEntries([at('0.5', 2), at('0.8', 4), at('0.9', 6)]) }
}

describe('parseBetaForecast', () => {
  it('accepts a well-formed forecast', () => {
    expect(parseBetaForecast(synthetic()).games).toHaveLength(1)
  })
  it.each([
    ['schema', (f: any) => { f.schema_version = 'beta-forecast-0' }, /unsupported schema/],
    ['disclaimer', (f: any) => { f.disclaimer = 'VALIDATED FORECAST' }, /disclaimer/],
    ['validation notice', (f: any) => { f.not_validated = 'highly accurate' }, /validation notice/],
    ['hash', (f: any) => { f.forecast_sha256 = 'x' }, /hash/],
    ['timing mode', (f: any) => { f.games[0].timing.mode = 'live' }, /bad timing mode/],
    ['pregame lie', (f: any) => { f.games[0].timing.mode = 'late_issued_historical_data_estimate' }, /disagrees with authentic_pregame/],
    ['withheld without reason', (f: any) => { f.games[0].players[0].stats.ast.reason = null }, /without a reason/],
    ['shown with reason', (f: any) => { f.games[0].players[0].stats.pts.reason = 'x' }, /carrying a reason/],
  ])('refuses a bad %s', (_n, mutate, err) => {
    const f = synthetic()
    mutate(f)
    expect(() => parseBetaForecast(f)).toThrow(err)
  })
})

describe('prediction intervals', () => {
  it('reads a v1 artifact unchanged, with no bounds on any cell', () => {
    const f = parseBetaForecast(synthetic())
    const p = f.games[0].players[0]
    expect(f.schema_version).toBe('beta-forecast-1')
    expect(p.stats.pts.intervals).toBeUndefined()
    expect(p.minutes.intervals).toBeUndefined()
  })

  it('accepts v2 bounds on minutes and on each statistic', () => {
    const p = parseBetaForecast(withIntervals()).games[0].players[0]
    expect(p.minutes.intervals).toMatchObject({ status: 'predicted' })
    expect(p.stats.pts.intervals).toMatchObject({
      status: 'predicted',
      levels: { '0.5': { lower: 18, upper: 22 }, '0.9': { lower: 14, upper: 26 } },
    })
  })

  it('accepts a shown statistic that abstains from bounds, with its reason', () => {
    const f = withIntervals()
    ;(f.games[0].players[0].stats.reb as any).intervals = { status: 'abstained', reason: 'interval_calibration_unavailable' }
    expect(parseBetaForecast(f).games[0].players[0].stats.reb.intervals)
      .toEqual({ status: 'abstained', reason: 'interval_calibration_unavailable' })
  })

  it.each([
    ['bounds around a withheld statistic', (f: any) => { f.games[0].players[0].stats.ast.intervals = bounds(5) }, /around a withheld estimate/],
    ['un-nested levels', (f: any) => { f.games[0].players[0].stats.pts.intervals.levels['0.5'].lower = 10 }, /not nested/],
    ['lower above upper', (f: any) => { f.games[0].players[0].stats.pts.intervals.levels['0.9'].lower = 99 }, /bad 0\.9 bound/],
    ['a negative bound', (f: any) => { f.games[0].players[0].stats.pts.intervals.levels['0.9'].lower = -1 }, /bad 0\.9 bound/],
    ['a missing level', (f: any) => { delete f.games[0].players[0].stats.pts.intervals.levels['0.8'] }, /missing 0\.8 bound/],
    ['a mislabelled level', (f: any) => { f.games[0].players[0].stats.pts.intervals.levels['0.8'].nominal_coverage = 0.85 }, /mislabelled 0\.8 bound/],
    ['an infinite bound', (f: any) => { f.games[0].players[0].stats.pts.intervals.levels['0.9'].upper = null }, /missing 0\.9 bound/],
    ['an abstention without a reason', (f: any) => { f.games[0].players[0].stats.ast.intervals = { status: 'abstained' } }, /withheld without a reason/],
    ['an unknown status', (f: any) => { f.games[0].players[0].stats.ast.intervals = { status: 'estimated' } }, /unknown interval status/],
    ['bounds on minutes around nothing', (f: any) => { f.games[0].players[0].minutes = { value: null, reason: 'x', intervals: bounds(30) } }, /minutes of a1/],
  ])('refuses %s', (_n, mutate, err) => {
    const f = withIntervals()
    mutate(f)
    expect(() => parseBetaForecast(f)).toThrow(err)
  })

  it('still refuses a schema it does not know', () => {
    const f = withIntervals()
    f.schema_version = 'beta-forecast-3' as any
    expect(() => parseBetaForecast(f)).toThrow(/unsupported schema/)
  })
})

describe('loadBetaForecast', () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'cg-beta-'))
  const file = path.join(tmp, 'beta.json')
  fs.writeFileSync(file, JSON.stringify(synthetic()))

  it('reads an absolute override file', () => {
    expect(loadBetaForecast({ NODE_ENV: 'production', COURTGEEK_BETA_FORECAST_FILE: file } as any, ROOT).status).toBe('ok')
  })
  it('refuses a relative override path', () => {
    expect(loadBetaForecast({ COURTGEEK_BETA_FORECAST_FILE: 'b.json' } as any, ROOT).status).toBe('unavailable')
  })
  it('reports unavailable when nothing is published', () => {
    expect(loadBetaForecast({} as any, tmp)).toEqual({ status: 'unavailable', reason: 'No forecast has been published yet.' })
  })
  it('refuses a corrupt published artifact rather than showing it', () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cg-beta-'))
    fs.mkdirSync(path.join(dir, path.dirname(PUBLISHED_PATH)), { recursive: true })
    fs.writeFileSync(path.join(dir, PUBLISHED_PATH), JSON.stringify({ ...synthetic(), disclaimer: 'x' }))
    expect(loadBetaForecast({} as any, dir).status).toBe('unavailable')
  })
})

describe('published Forecast Lab', () => {
  it('the published artifact parses', () => {
    expect(loadBetaForecast({} as any, ROOT).status).toBe('ok')
  })
  // Owner instruction 2026-11-18: primary navigation is the six consumer
  // destinations, and Forecast Lab is not one of them. The route, its artifact
  // and its access control are untouched — only the chrome stopped offering it,
  // so what is worth guarding is the opposite of what this once asserted.
  it('is published on /forecast, with no gate left anywhere', () => {
    expect(fs.existsSync(path.join(ROOT, 'src/app/(app)/beta-forecast/page.tsx'))).toBe(false)
    const forecast = fs.readFileSync(path.join(ROOT, 'src/app/(app)/forecast/page.tsx'), 'utf8')
    expect(forecast).toMatch(/BetaForecastSection/)
    // the page reads the narrowed view, never the research artifact itself
    expect(forecast).toMatch(/loadPublicForecast\(\)/)
    expect(forecast).not.toMatch(/loadBetaForecast/)
    // /projections went back to team and season work alone
    const projections = fs.readFileSync(path.join(ROOT, 'src/app/(app)/projections/page.tsx'), 'utf8')
    expect(projections).not.toMatch(/BetaForecastSection|loadBetaForecast|loadPublicForecast|ProjectionsTabs/)
    // the old route resolves, and nothing asks for a password any more
    const middleware = fs.readFileSync(path.join(ROOT, 'src/middleware.ts'), 'utf8')
    expect(middleware).toMatch(/\/beta-forecast/)
    expect(middleware).toMatch(/NextResponse\.redirect/)
    expect(middleware).not.toMatch(/WWW-Authenticate|FORECAST_LAB_PASSWORD|forecastLabAccess|401/)
    expect(fs.existsSync(path.join(ROOT, 'src/lib/forecastLabAccess.ts'))).toBe(false)
  })
})
