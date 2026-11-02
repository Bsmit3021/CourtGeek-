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
export const PLAYER_HISTORY_WINDOWS = [3, 5, 10] as const
export type PlayerHistoryWindow = (typeof PLAYER_HISTORY_WINDOWS)[number]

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

export function getPlayerHistoryArtifact(): PlayerHistoryArtifact | null {
  return readJson<PlayerHistoryArtifact>(COURTGEEK_DIR, 'player_history.json')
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

/**
 * The window a `?games=` parameter asks for.
 *
 * Anything unrecognised falls back to the widest published window rather
 * than the narrowest: a bad parameter must not quietly hide observations.
 */
export function playerHistoryWindow(value: unknown): PlayerHistoryWindow {
  const asked = Number(Array.isArray(value) ? value[0] : value)
  return (PLAYER_HISTORY_WINDOWS as readonly number[]).includes(asked)
    ? (asked as PlayerHistoryWindow)
    : 10
}
