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
  it('keeps its route and its password gate while staying out of the chrome', () => {
    expect(fs.existsSync(path.join(ROOT, 'src/app/(app)/beta-forecast/page.tsx'))).toBe(true)
    expect(fs.readFileSync(path.join(ROOT, 'src/middleware.ts'), 'utf8')).toMatch(/\/beta-forecast/)
    expect(fs.readFileSync(path.join(ROOT, 'src/components/shell/AppShell.tsx'), 'utf8')).not.toMatch(/'\/beta-forecast'/)
  })
})
