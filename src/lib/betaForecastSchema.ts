/** Forecast Lab artifact types and constants. Browser-safe: no Node imports. */
/**
 * `beta-forecast-2` adds an optional `intervals` block to a stat cell; nothing else changed, so v1
 * is the same artifact without intervals. Both are read: the published snapshots are write-once and
 * the page view carries games forward for 30 hours, so a v2 view can hold v1 games.
 */
export const BETA_SCHEMA = 'beta-forecast-2'
export const SUPPORTED_SCHEMAS = ['beta-forecast-1', 'beta-forecast-2'] as const
export type BetaSchema = (typeof SUPPORTED_SCHEMAS)[number]
export const DISCLAIMER = 'BETA — EXPERIMENTAL MODEL ESTIMATES'
export const PREGAME = 'pregame'
export const LATE = 'late_issued_historical_data_estimate'
export const STATS = ['pts', 'reb', 'ast'] as const
export type Stat = (typeof STATS)[number]
/** The 8D.2 levels, narrowest first. The nesting check relies on that order. */
export const INTERVAL_LEVELS = ['0.5', '0.8', '0.9'] as const
export type IntervalLevel = (typeof INTERVAL_LEVELS)[number]
export const INTERVAL_LABEL: Record<IntervalLevel, string> = { '0.5': '50%', '0.8': '80%', '0.9': '90%' }

export interface IntervalBound { nominal_coverage: number; lower: number; upper: number }
/** Bounds, or an explicit abstention. Never a bound around a number the artifact does not hold. */
export type Intervals =
  | { status: 'predicted'; levels: Record<IntervalLevel, IntervalBound> }
  | { status: 'abstained'; reason: string }

export interface Cell { value: number | null; reason: string | null; intervals?: Intervals }
export interface Timing {
  mode: typeof PREGAME | typeof LATE
  issued_at_utc: string
  scheduled_tipoff_utc: string
  minutes_before_tipoff: number | null
  minutes_after_tipoff: number | null
  authentic_pregame: boolean
  note: string | null
}
export interface BetaPlayer {
  athlete_id: string
  name: string
  team: string
  opponent: string
  participation: number | null
  minutes: Cell
  stats: Record<Stat, Cell>
  baseline_8b: Partial<Record<'minutes' | Stat, number>>
  reasons: string[]
}
export interface BetaGame {
  game_id: string
  fixture: string
  home: string
  away: string
  tipoff_utc: string
  freshness: Record<string, string>
  timing: Timing
  players: BetaPlayer[]
}
export interface BetaForecast {
  schema_version: BetaSchema
  disclaimer: string
  not_validated: string
  /** Present from v2: nominal coverage only, not an accuracy claim. */
  interval_notice?: string
  generated_at_utc: string
  warehouse_sha256: string
  model_provenance: Record<string, unknown>
  gate: Record<string, unknown>
  quarantine: Record<string, unknown>
  counts: Record<string, number>
  games: BetaGame[]
  forecast_sha256: string
}

export type BetaResult =
  | { status: 'ok'; forecast: BetaForecast }
  | { status: 'unavailable'; reason: string }

/*
 * What the page is allowed to show.
 *
 * The published artifact is a research record: it carries model hashes, the integrity gate's
 * verdict, the quarantine, the warehouse and forecast digests, the 8B baseline beside every
 * estimate, and a snapshot reference per game. None of that belongs on a public page, and the way
 * to be sure it never appears is for the view never to hold it -- not to remember to strip it.
 *
 * So these types are an allowlist, not an omission: `toPublicForecast` builds each field by hand,
 * and a field added to the research artifact tomorrow cannot reach a reader without someone
 * adding it here on purpose. `BetaForecastSection` takes this type and not `BetaForecast`, so the
 * component cannot render what the view model does not carry.
 */
export interface PublicPlayer {
  athlete_id: string
  name: string
  team: string
  opponent: string
  participation: number | null
  minutes: Cell
  stats: Record<Stat, Cell>
  /** Why an estimate is absent. Kept: an abstention that does not say why is not honest. */
  reasons: string[]
}
export interface PublicTiming {
  mode: typeof PREGAME | typeof LATE
  issued_at_utc: string
  note: string | null
}
export interface PublicGame {
  game_id: string
  fixture: string
  home: string
  away: string
  tipoff_utc: string
  timing: PublicTiming
  players: PublicPlayer[]
}
export interface PublicForecast {
  generated_at_utc: string
  /** The INCONCLUSIVE notice, reproduced from the artifact rather than restated. */
  not_validated: string
  games: PublicGame[]
}

export type PublicResult =
  | { status: 'ok'; forecast: PublicForecast }
  | { status: 'unavailable'; reason: string }
