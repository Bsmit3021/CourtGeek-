/**
 * The player projections as a public page may hold them.
 *
 * Reads the same published artifact as before and validates it with the same strict parse --
 * an unexpected schema, an altered disclaimer, a missing INCONCLUSIVE notice, a withheld estimate
 * with no reason, a shown one carrying one, or an interval that is malformed, un-nested or wrapped
 * around a withheld statistic is still refused rather than shown. Nothing about the safeguards
 * changed; what changed is who may read the result.
 *
 * Then it narrows. `toPublicForecast` copies field by field into `PublicForecast`, so the model
 * hashes, the integrity gate's verdict, the quarantine, the warehouse and forecast digests, the 8B
 * baselines and the per-game snapshot reference are not stripped out -- they are never put in. A
 * field added to the research artifact tomorrow cannot reach a reader by default.
 */
import { loadBetaForecast } from './betaForecast'
import { STATS, type BetaForecast, type Cell, type PublicForecast, type PublicResult, type Stat } from './betaForecastSchema'

/** A statistic as shown: the number, why it is absent, and its bounds. Nothing else. */
const cell = (c: Cell): Cell => ({
  value: c.value,
  reason: c.reason,
  ...(c.intervals === undefined ? {} : { intervals: c.intervals }),
})

export function toPublicForecast(doc: BetaForecast): PublicForecast {
  return {
    generated_at_utc: doc.generated_at_utc,
    not_validated: doc.not_validated,
    games: doc.games.map((g) => ({
      game_id: g.game_id,
      fixture: g.fixture,
      home: g.home,
      away: g.away,
      tipoff_utc: g.tipoff_utc,
      timing: {
        mode: g.timing.mode,
        issued_at_utc: g.timing.issued_at_utc,
        note: g.timing.note,
      },
      players: g.players.map((p) => ({
        athlete_id: p.athlete_id,
        name: p.name,
        team: p.team,
        opponent: p.opponent,
        participation: p.participation,
        minutes: cell(p.minutes),
        stats: Object.fromEntries(STATS.map((s) => [s, cell(p.stats[s])])) as Record<Stat, Cell>,
        reasons: [...p.reasons],
      })),
    })),
  }
}

export function loadPublicForecast(
  env: NodeJS.ProcessEnv = process.env,
  cwd: string = process.cwd(),
): PublicResult {
  const read = loadBetaForecast(env, cwd)
  return read.status === 'ok'
    ? { status: 'ok', forecast: toPublicForecast(read.forecast) }
    : read
}
