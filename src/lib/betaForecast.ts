/**
 * Forecast Lab loader (beta).
 *
 * Reads the `beta-forecast-1` artifact written by `backend/scripts/research_beta_forecast.py`.
 * The published copy lives at `backend/data/courtgeek/forecast_lab.json`;
 * `COURTGEEK_BETA_FORECAST_FILE` (an absolute path) overrides it for local runs.
 *
 * Validation is strict: an unexpected schema, a missing or altered disclaimer, or a game whose
 * timing label disagrees with its own `authentic_pregame` flag is refused rather than shown.
 */
import fs from 'node:fs'
import path from 'node:path'

import { BETA_SCHEMA, DISCLAIMER, LATE, PREGAME, STATS, type BetaForecast, type BetaResult } from './betaForecastSchema'

export * from './betaForecastSchema'

export function parseBetaForecast(doc: unknown): BetaForecast {
  const f = doc as BetaForecast
  if (!f || typeof f !== 'object') throw new Error('forecast is not an object')
  if (f.schema_version !== BETA_SCHEMA) throw new Error(`unsupported schema ${String(f.schema_version)}`)
  if (f.disclaimer !== DISCLAIMER) throw new Error('beta disclaimer missing or altered')
  if (!f.not_validated || !/INCONCLUSIVE/.test(f.not_validated)) throw new Error('validation notice missing')
  if (!/^[0-9a-f]{64}$/.test(f.forecast_sha256 ?? '')) throw new Error('forecast hash missing')
  if (!Array.isArray(f.games)) throw new Error('games missing')
  for (const g of f.games) {
    const t = g.timing
    if (!t || (t.mode !== PREGAME && t.mode !== LATE)) throw new Error(`bad timing mode for ${g.game_id}`)
    if (t.authentic_pregame !== (t.mode === PREGAME)) {
      throw new Error(`timing label disagrees with authentic_pregame for ${g.game_id}`)
    }
    for (const p of g.players ?? []) {
      for (const s of STATS) {
        const c = p.stats?.[s]
        if (!c) throw new Error(`missing ${s} cell for ${p.athlete_id}`)
        // a withheld statistic must carry a reason and no number; a shown one must carry no reason
        if (c.value === null && !c.reason) throw new Error(`withheld ${s} without a reason for ${p.athlete_id}`)
        if (c.value !== null && c.reason) throw new Error(`shown ${s} carrying a reason for ${p.athlete_id}`)
      }
    }
  }
  return f
}

export const PUBLISHED_PATH = 'backend/data/courtgeek/forecast_lab.json'

/** Reads the published artifact, or the absolute file named by the environment. */
export function loadBetaForecast(env: NodeJS.ProcessEnv = process.env, cwd: string = process.cwd()): BetaResult {
  const override = env.COURTGEEK_BETA_FORECAST_FILE
  if (override && !path.isAbsolute(override)) return { status: 'unavailable', reason: 'forecast path must be absolute' }
  const file = override || path.join(cwd, PUBLISHED_PATH)
  if (!fs.existsSync(file)) return { status: 'unavailable', reason: 'No forecast has been published yet.' }
  try {
    return { status: 'ok', forecast: parseBetaForecast(JSON.parse(fs.readFileSync(file, 'utf8'))) }
  } catch (err) {
    return { status: 'unavailable', reason: err instanceof Error ? err.message : String(err) }
  }
}
