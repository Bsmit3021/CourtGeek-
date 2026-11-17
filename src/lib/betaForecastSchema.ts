/** Forecast Lab artifact types and constants. Browser-safe: no Node imports. */
export const BETA_SCHEMA = 'beta-forecast-1'
export const DISCLAIMER = 'BETA — EXPERIMENTAL MODEL ESTIMATES'
export const PREGAME = 'pregame'
export const LATE = 'late_issued_historical_data_estimate'
export const STATS = ['pts', 'reb', 'ast'] as const
export type Stat = (typeof STATS)[number]

export interface Cell { value: number | null; reason: string | null }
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
  schema_version: typeof BETA_SCHEMA
  disclaimer: string
  not_validated: string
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
