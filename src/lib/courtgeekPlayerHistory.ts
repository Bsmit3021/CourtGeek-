/**
 * Reading CourtGeek's published player history.
 *
 * Same discipline as `artifacts.ts`, for the same reason: the warehouse is a
 * gitignored SQLite file republished as a release asset, Next reads its data
 * off disk at build time, and the deployed site has no database. So a player
 * surface reads what `backend/scripts/build_player_history.py` wrote, and
 * **nothing here queries, aggregates or derives**. A mean over these rows
 * would be a statistic nobody specified; the artifact carries observations.
 *
 * **Observed, never predicted.** `basis: 'observed'` rides on the artifact
 * and on every entry, and every row carries the provider's own `source`,
 * `source_hash` and `observed_at`. No field here came from a model.
 *
 * **Missing is missing.** Every statistic is `number | null`. `null` means the
 * provider published no value; `0` means it published a zero. A page renders
 * those differently or it is lying about coverage.
 *
 * **A DNP is not in the window.** The publisher excludes them and reports
 * `dnp_games` instead, so "he sat out three of the last eight" survives.
 */

import fs from 'node:fs'
import path from 'node:path'
import { providerId, type AthleteIdentity } from './athleteIdentity'

const COURTGEEK_DIR = path.join(process.cwd(), 'backend', 'data', 'courtgeek')

/** The windows the published contract serves. */
export const PLAYER_HISTORY_WINDOWS = [3, 5, 10, 20] as const
export type PlayerHistoryWindow = (typeof PLAYER_HISTORY_WINDOWS)[number]
/** The most observations any published athlete may carry. */
export const PLAYER_HISTORY_MAX_WINDOW = 20

export interface PlayerHistoryIdentity {
  provider: string
  athlete_id: string
  display_name: string
  short_name: string | null
  guid: string | null
}

export interface PlayerObservation {
  game_id: string
  date_utc: string
  season: number
  season_type: number
  team_id: number
  team: string | null
  team_abbreviation: string | null
  opponent_team_id: number | null
  opponent: string | null
  opponent_abbreviation: string | null
  home: boolean | null
  starter: boolean | null
  ejected: boolean | null
  minutes: number | null
  pts: number | null
  reb: number | null
  ast: number | null
  source: string
  source_hash: string
  observed_at: string
}

export interface PlayerHistory {
  identity: PlayerHistoryIdentity
  /** How many observations this result holds at most. */
  window: number
  basis: 'observed'
  /** Completed games played over the whole corpus, not just the window. */
  completed_observations: number
  /** Completed games recorded as a DNP, and therefore absent below. */
  dnp_games: number
  /** True when the player has played more games than the window shows. */
  truncated: boolean
  /** Oldest first. */
  observations: PlayerObservation[]
}

export interface PlayerHistoryArtifact {
  generated_at: string
  schema_version: number
  basis: 'observed'
  window_max: number
  athletes: number
  observations: number
  players: Record<string, PlayerHistory>
}

function readJson<T>(dir: string, file: string): T | null {
  try {
    return JSON.parse(fs.readFileSync(path.join(dir, file), 'utf8')) as T
  } catch {
    // A missing artifact means the publisher has not run. That is a real,
    // reportable state and the caller says so, rather than rendering an
    // empty history that reads as "this player has never played".
    return null
  }
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const isCount = (value: unknown): value is number => Number.isInteger(value) && (value as number) >= 0
/** A published number or an explicit absence. Anything else is neither. */
const isStatistic = (value: unknown): boolean => value === null || Number.isFinite(value)

/**
 * What is wrong with a published artifact, or null if it keeps the contract.
 *
 * It checks the promises the readers rely on: the observed basis, a window no
 * wider than the contract and honoured by every athlete, counts that match the
 * rows, canonical keys, one season, oldest-first order with no repeated game,
 * and statistics that are numbers or null. A narrower window (a file published
 * before the contract widened) is valid.
 */
export function playerHistoryProblem(value: unknown): string | null {
  if (!isRecord(value) || !isRecord(value.players)) return 'not a player-history artifact'
  const { basis, window_max: max, players } = value
  if (basis !== 'observed') return 'basis is not observed'
  if (typeof value.generated_at !== 'string' || !isCount(value.schema_version)) return 'publication stamp missing'
  if (!isCount(max) || max < 1 || max > PLAYER_HISTORY_MAX_WINDOW) return `window_max ${String(max)} is outside the contract`
  let rows = 0
  const seasons = new Set<unknown>()
  for (const [key, entry] of Object.entries(players)) {
    if (!isRecord(entry) || !isRecord(entry.identity) || !Array.isArray(entry.observations)) return `${key}: malformed entry`
    if (key !== `${String(entry.identity.provider)}:${String(entry.identity.athlete_id)}`) return `${key}: key does not match identity`
    if (entry.basis !== 'observed') return `${key}: basis is not observed`
    const { observations, completed_observations: completed } = entry
    if (observations.length > max) return `${key}: more observations than window_max`
    if (!isCount(completed) || completed < observations.length || !isCount(entry.dnp_games)) return `${key}: counts disagree with rows`
    const games = new Set<unknown>()
    let previous = -Infinity
    for (const row of observations) {
      if (!isRecord(row) || typeof row.game_id !== 'string' || typeof row.date_utc !== 'string') return `${key}: malformed observation`
      const at = Date.parse(row.date_utc)
      if (!(at >= previous)) return `${key}: observations are not oldest first`
      previous = at
      games.add(row.game_id)
      seasons.add(row.season)
      if (![row.minutes, row.pts, row.reb, row.ast].every(isStatistic)) return `${key}: a statistic is neither a number nor null`
    }
    if (games.size !== observations.length) return `${key}: repeated game`
    rows += observations.length
  }
  if (seasons.size > 1) return 'observations span more than one season'
  if (value.athletes !== Object.keys(players).length || value.observations !== rows) return 'totals disagree with the entries'
  return null
}

/**
 * The published artifact, or null when it is absent or breaks the contract:
 * a file that cannot be trusted reads as unpublished, never as short histories.
 */
export function getPlayerHistoryArtifact(): PlayerHistoryArtifact | null {
  const raw = readJson<unknown>(COURTGEEK_DIR, 'player_history.json')
  if (raw === null) return null
  const problem = playerHistoryProblem(raw)
  if (problem) {
    console.error(`player_history.json rejected: ${problem}`)
    return null
  }
  return raw as PlayerHistoryArtifact
}

/** `provider:athlete_id` — the artifact's key, and the identity it mirrors. */
export function playerHistoryKey(identity: AthleteIdentity): string | null {
  const id = providerId(identity.id)
  return id ? `${identity.provider}:${id}` : null
}

/**
 * The player's last `window` observations, oldest first.
 *
 * Pure, so the slicing rule is testable without touching the disk. Returns
 * `null` when the artifact holds no entry for this identity — *we have never
 * observed this player*, which is not the same as a player with no completed
 * games, who has an entry with an empty `observations` array.
 *
 * A window wider than the artifact published is served at the published
 * width rather than refused: a short history is a short history, and
 * `truncated` and `completed_observations` say what is missing.
 */
export function selectPlayerHistory(
  artifact: PlayerHistoryArtifact | null,
  identity: AthleteIdentity,
  window: PlayerHistoryWindow,
): PlayerHistory | null {
  const key = artifact && playerHistoryKey(identity)
  const entry = key ? artifact.players[key] : undefined
  if (!artifact || !entry) return null

  const observations = entry.observations.slice(-window)
  return {
    ...entry,
    window,
    observations,
    truncated: entry.completed_observations > observations.length,
  }
}

export function getPlayerHistory(
  identity: AthleteIdentity,
  window: PlayerHistoryWindow,
): PlayerHistory | null {
  return selectPlayerHistory(getPlayerHistoryArtifact(), identity, window)
}

/* ------------------------------------------------------------------- view */

/**
 * The three ways there can be no history, told apart.
 *
 * `selectPlayerHistory` collapses two of them into `null`, which is the right
 * shape for a caller that only wants rows and the wrong one for a page: *the
 * publisher has not run*, *we have never observed this player* and *this
 * player has not completed a game* are three different sentences, and a
 * surface that renders one message for all three is guessing at which.
 */
export type PlayerHistoryView =
  | { status: 'observed'; window: PlayerHistoryWindow; artifact: PlayerHistoryArtifact; history: PlayerHistory }
  | { status: 'no_completed_appearances'; window: PlayerHistoryWindow; artifact: PlayerHistoryArtifact; history: PlayerHistory }
  | { status: 'athlete_unobserved'; window: PlayerHistoryWindow; artifact: PlayerHistoryArtifact; history: null }
  | { status: 'artifact_unavailable'; window: PlayerHistoryWindow; artifact: null; history: null }

/** Pure, so every state is reachable in a test without touching the disk. */
export function playerHistoryView(
  artifact: PlayerHistoryArtifact | null,
  identity: AthleteIdentity,
  window: PlayerHistoryWindow,
): PlayerHistoryView {
  if (!artifact) return { status: 'artifact_unavailable', window, artifact: null, history: null }
  const history = selectPlayerHistory(artifact, identity, window)
  if (!history) return { status: 'athlete_unobserved', window, artifact, history: null }
  if (!history.observations.length)
    return { status: 'no_completed_appearances', window, artifact, history }
  return { status: 'observed', window, artifact, history }
}

export function getPlayerHistoryView(
  identity: AthleteIdentity,
  window: PlayerHistoryWindow,
): PlayerHistoryView {
  return playerHistoryView(getPlayerHistoryArtifact(), identity, window)
}

/* -------------------------------------------------------------- freshness */

/**
 * How recent the record is, told from evidence the site already holds.
 *
 * **`generated_at` is not a heartbeat.** The daily workflow skips the commit
 * when only the timestamp would change, so the deployed artifact keeps its
 * old `generated_at` through every day without games. Its age says nothing
 * about whether the pipeline is running: it is shown as a publication time
 * and never classified.
 *
 * Two independent facts are classified instead:
 *
 * - **`finals`**: the games this site has published as final
 *   (`live_record.json`, written by the same daily run before player
 *   ingestion). One that tipped off after the record's latest game is a game
 *   the record is missing: `delayed`. It is not a complete schedule (it holds
 *   only games forecast before tip-off), so its silence does not prove the
 *   record complete.
 * - **`ingestion`**: `ingestionHealth`, the site's existing rule for the
 *   warehouse's ESPN check. That check succeeds on a night with no games, so
 *   an idle schedule stays fresh. When it is `stale` the daily run itself has
 *   stopped. It runs BEFORE player ingestion, so a fresh check does not prove
 *   player ingestion succeeded.
 *
 * **Nothing here can prove the record complete.** Player ingestion can fail
 * after a fresh check, on games `finals` does not track, and a game missing
 * from earlier in the record is newer than nothing. So the best state is
 * `checked` — the run is alive and no tracked final is newer than the record
 * — never "up to date". Anything short of that is `unconfirmed`: the
 * publication time is shown and no status is claimed.
 */
export interface PlayerHistoryFreshnessEvidence {
  finals: ReadonlyArray<{ game_id: string; tipoff_utc: string }> | null
  ingestion: { status: string; last_success_at: string | null }
}

type FreshnessBase = {
  published_at: string
  /** Tip-off of the most recent game in the record, or null if it has none. */
  latest_game_at: string | null
  /** The site's last successful ESPN check, when one is known. */
  checked_at: string | null
}

export type PlayerHistoryFreshness =
  | (FreshnessBase & { status: 'checked' })
  | (FreshnessBase & { status: 'delayed'; missing_games: number; latest_missing_at: string })
  | (FreshnessBase & { status: 'stale' })
  | (FreshnessBase & { status: 'unconfirmed' })

/** Pure: `ingestion` already carries the clock, so no `now` is taken here. */
export function playerHistoryFreshness(
  artifact: PlayerHistoryArtifact,
  { finals, ingestion }: PlayerHistoryFreshnessEvidence,
): PlayerHistoryFreshness {
  let latest = -Infinity
  let latest_game_at: string | null = null
  for (const entry of Object.values(artifact.players))
    for (const { date_utc } of entry.observations) {
      const at = Date.parse(date_utc)
      if (at > latest) [latest, latest_game_at] = [at, date_utc]
    }
  const base: FreshnessBase = {
    published_at: artifact.generated_at,
    latest_game_at,
    checked_at: ingestion.last_success_at,
  }

  if (ingestion.status === 'stale') return { ...base, status: 'stale' }

  const missing = (finals ?? []).filter(game => Date.parse(game.tipoff_utc) > latest)
  if (missing.length) {
    const latest_missing_at = missing.reduce((a, b) =>
      Date.parse(b.tipoff_utc) > Date.parse(a.tipoff_utc) ? b : a,
    ).tipoff_utc
    return { ...base, status: 'delayed', missing_games: missing.length, latest_missing_at }
  }

  return finals && ingestion.status === 'fresh'
    ? { ...base, status: 'checked' }
    : { ...base, status: 'unconfirmed' }
}
