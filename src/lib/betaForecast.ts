/**
 * Forecast Lab loader (beta).
 *
 * Reads the `beta-forecast-2` artifact written by `backend/scripts/research_beta_forecast.py`, and
 * `beta-forecast-1` unchanged -- v2 only adds optional interval bounds to a stat cell, so a v1
 * artifact is the same thing without them. Both are accepted because the published snapshots are
 * write-once and the page view carries each game forward for 30 hours after tip-off, so a v2 view
 * can legitimately hold v1 games for a while after the generator starts writing v2.
 * The published copy lives at `backend/data/courtgeek/forecast_lab.json`;
 * `COURTGEEK_BETA_FORECAST_FILE` (an absolute path) overrides it for local runs.
 *
 * Validation is strict: an unexpected schema, a missing or altered disclaimer, a game whose timing
 * label disagrees with its own `authentic_pregame` flag, or an interval block that is malformed,
 * un-nested or wrapped around a withheld statistic is refused rather than shown.
 */
import fs from 'node:fs'
import path from 'node:path'

import {
  DISCLAIMER, INTERVAL_LEVELS, LATE, PREGAME, STATS, SUPPORTED_SCHEMAS,
  type BetaForecast, type BetaResult, type BetaSchema, type Cell, type IntervalLevel,
} from './betaForecastSchema'

export * from './betaForecastSchema'

const finite = (x: unknown): x is number => typeof x === 'number' && Number.isFinite(x)

/**
 * One cell's interval block, checked against the bounds the backend sealed.
 *
 * The same invariants the generator enforces, re-checked on what actually arrived: three labelled
 * levels, 0 <= lower <= upper at each, and 50% inside 80% inside 90%. Bounds around a withheld
 * statistic are refused -- that is the one way this artifact could imply an estimate it does not
 * hold. A shown number with no bounds is fine and says why in the cell: the frozen 8D.2
 * calibration can be absent for a run. A cell with no `intervals` key at all is a v1 cell.
 */
function checkIntervals(cell: Cell, where: string): void {
  const iv = cell.intervals
  if (iv === undefined) return
  if (!iv || typeof iv !== 'object') throw new Error(`malformed intervals for ${where}`)
  if (iv.status === 'abstained') {
    if (!iv.reason) throw new Error(`intervals withheld without a reason for ${where}`)
    return
  }
  if (iv.status !== 'predicted') throw new Error(`unknown interval status for ${where}`)
  if (cell.value === null) throw new Error(`intervals around a withheld estimate for ${where}`)
  const bounds = INTERVAL_LEVELS.map((lvl: IntervalLevel) => {
    const b = iv.levels?.[lvl]
    if (!b || !finite(b.lower) || !finite(b.upper)) throw new Error(`missing ${lvl} bound for ${where}`)
    if (b.nominal_coverage !== Number(lvl)) throw new Error(`mislabelled ${lvl} bound for ${where}`)
    if (b.lower < 0 || b.lower > b.upper) throw new Error(`bad ${lvl} bound for ${where}`)
    return b
  })
  for (let i = 0; i + 1 < bounds.length; i += 1) {
    const [tight, wide] = [bounds[i], bounds[i + 1]]
    if (wide.lower > tight.lower || tight.upper > wide.upper) {
      throw new Error(`intervals are not nested for ${where}`)
    }
  }
}

export function parseBetaForecast(doc: unknown): BetaForecast {
  const f = doc as BetaForecast
  if (!f || typeof f !== 'object') throw new Error('forecast is not an object')
  if (!SUPPORTED_SCHEMAS.includes(f.schema_version as BetaSchema)) {
    throw new Error(`unsupported schema ${String(f.schema_version)}`)
  }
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
        checkIntervals(c, `${s} of ${p.athlete_id}`)
      }
      if (p.minutes) checkIntervals(p.minutes, `minutes of ${p.athlete_id}`)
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
