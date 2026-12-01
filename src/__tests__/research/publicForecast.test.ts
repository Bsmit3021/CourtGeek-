/** @jest-environment node */
/**
 * What a public reader gets, and what they do not.
 *
 * The estimates are published now, so the question is no longer who may read them but what
 * travels with them. The published artifact is a research record: model hashes, the integrity
 * gate's verdict, the quarantine, the warehouse and forecast digests, an 8B baseline beside every
 * estimate, a snapshot reference per game. None of that belongs on a public page.
 *
 * `toPublicForecast` is an allowlist, so these tests check the property that follows from that:
 * a field nobody listed cannot appear, including one that does not exist yet.
 */
import fs from 'node:fs'
import path from 'node:path'

import { parseBetaForecast } from '@/lib/betaForecast'
import { STATS } from '@/lib/betaForecastSchema'
import { loadPublicForecast, toPublicForecast } from '@/lib/publicForecast'

const ROOT = path.resolve(__dirname, '../../..')
const published = () =>
  parseBetaForecast(JSON.parse(fs.readFileSync(path.join(ROOT, 'backend/data/courtgeek/forecast_lab.json'), 'utf8')))

const keysDeep = (value: unknown, into = new Set<string>()): Set<string> => {
  if (Array.isArray(value)) value.forEach((v) => keysDeep(v, into))
  else if (value && typeof value === 'object') {
    for (const [k, v] of Object.entries(value)) { into.add(k); keysDeep(v, into) }
  }
  return into
}

describe('the published artifact still validates strictly', () => {
  it('is parsed by the same loader, with the same refusals', () => {
    expect(() => published()).not.toThrow()
    expect(() => parseBetaForecast({ ...published(), schema_version: 'beta-forecast-9' }))
      .toThrow(/unsupported schema/)
    expect(() => parseBetaForecast({ ...published(), disclaimer: 'VALIDATED' })).toThrow(/disclaimer/)
  })

  it('refuses to publish anything when the artifact will not parse', () => {
    const read = loadPublicForecast({ NODE_ENV: 'production', COURTGEEK_BETA_FORECAST_FILE: '/nowhere/absent.json' } as unknown as NodeJS.ProcessEnv, ROOT)
    expect(read.status).toBe('unavailable')
  })
})

describe('the public view carries the projections', () => {
  const view = toPublicForecast(published())

  it('keeps every game and every player', () => {
    const doc = published()
    expect(view.games).toHaveLength(doc.games.length)
    expect(view.games.flatMap((g) => g.players)).toHaveLength(doc.games.flatMap((g) => g.players).length)
  })

  it('keeps the numbers a reader came for', () => {
    const p = view.games.flatMap((g) => g.players).find((q) => q.stats.pts.value !== null)!
    expect(typeof p.name).toBe('string')
    expect(p.team && p.opponent).toBeTruthy()
    expect(typeof p.participation).toBe('number')
    expect(typeof p.minutes.value).toBe('number')
    for (const s of STATS) expect(typeof p.stats[s].value).toBe('number')
  })

  it('keeps the abstention reasons, so a dash still says why', () => {
    const withheld = view.games.flatMap((g) => g.players).find((q) => q.stats.pts.value === null)
    if (withheld) expect(withheld.stats.pts.reason).toBeTruthy()
  })

  it('keeps the intervals where the artifact has them', () => {
    const doc = published()
    const hasIntervals = doc.games.some((g) => g.players.some((p) => p.stats.pts.intervals !== undefined))
    const shown = view.games.some((g) => g.players.some((p) => p.stats.pts.intervals !== undefined))
    expect(shown).toBe(hasIntervals)
  })

  it('keeps the issuance timing and the last-updated stamp', () => {
    expect(view.generated_at_utc).toBe(published().generated_at_utc)
    expect(view.not_validated).toMatch(/INCONCLUSIVE/)
    for (const g of view.games) expect(['pregame', 'late_issued_historical_data_estimate']).toContain(g.timing.mode)
  })
})

describe('and nothing else', () => {
  const keys = keysDeep(toPublicForecast(published()))

  it.each([
    'model_provenance', 'gate', 'quarantine', 'warehouse_sha256', 'forecast_sha256',
    'baseline_8b', 'snapshot', 'freshness', 'label', 'counts', 'schema_version',
  ])('does not carry %s', (key) => {
    expect(keysDeep(published()).has(key)).toBe(true)   // it is in the research artifact
    expect(keys.has(key)).toBe(false)                   // and not in what a reader gets
  })

  it('carries no hash, protocol id or artifact path anywhere in it', () => {
    const body = JSON.stringify(toPublicForecast(published()))
    expect(body).not.toMatch(/[0-9a-f]{40}/)
    expect(body).not.toMatch(/sha256|player_uncertainty|protocol|RESEARCH_ONLY|warehouse/i)
  })

  it('cannot carry a field added to the research artifact later', () => {
    const doc = published()
    const tampered = {
      ...doc,
      secret_future_field: 'leak',
      games: doc.games.map((g) => ({
        ...g,
        another_secret: 'leak',
        players: g.players.map((p) => ({ ...p, private_metadata: 'leak' })),
      })),
    }
    expect(JSON.stringify(toPublicForecast(tampered))).not.toMatch(/leak/)
  })

  it('is the type the component takes, so it cannot render what it does not hold', () => {
    const read = (file: string) => fs.readFileSync(path.join(ROOT, file), 'utf8')
    expect(read('src/components/predictions/PlayerPanel.tsx')).toMatch(/forecast: PublicForecast\n/)
    for (const file of ['predictions/PlayerPanel', 'predictions/ProjectionTable', 'predictions/ProjectionCards', 'predictions/PredictionsView', 'game/GameProjections', 'game/SavedPrediction']) {
      expect(read(`src/components/${file}.tsx`)).not.toMatch(/baseline_8b|model_provenance|warehouse_sha256|forecast\.gate|BetaForecast\b/)
    }
  })
})
