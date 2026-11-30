/**
 * What was saved before a game beside what happened. Nothing is estimated here:
 * each side is a published value, and a comparison exists only when the saved
 * record and the archived result demonstrably describe the same game.
 */

import type { LiveRecord } from './artifacts'
import type { PublicGame, PublicPlayer } from './betaForecastSchema'
// Types only: these modules reach the filesystem.
import type { PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import type { GameBoxScore } from './espn'
import type { ArchiveGame } from './history'
import type { SavedPlayerForecast } from './savedForecast'

export type SavedOutcome =
  | {
    status: 'matched'
    /** The saved home win chance, as published. */
    pHome: number
    expMargin: number | null
    expTotal: number | null
    savedAt: string
    modelVersion: string | null
    homeWon: boolean
    /** Home minus away. */
    margin: number
    total: number
  }
  /** `mismatch`: a record exists but does not agree with the archived result. */
  | { status: 'none' | 'mismatch' }

type RecordRow = LiveRecord['games'][number] & { generated_at?: string; model_version?: string }

export function savedOutcome(game: ArchiveGame, record: LiveRecord | null): SavedOutcome {
  const row = record?.games?.find((r) => r.game_id === game.id) as RecordRow | undefined
  if (!row) return { status: 'none' }
  const savedAt = row.generated_at
  const saved = savedAt ? Date.parse(savedAt) : NaN
  const margin = game.home_score - game.away_score
  const agrees = saved < Date.parse(game.date) && saved < Date.parse(row.tipoff_utc)
    && row.home_team === game.home && row.away_team === game.away
    && row.margin === margin && row.total === game.home_score + game.away_score
    && row.home_won === margin > 0
  if (!agrees) return { status: 'mismatch' }
  return {
    status: 'matched', pHome: row.p_home, expMargin: row.exp_margin, expTotal: row.exp_total,
    savedAt: savedAt!, modelVersion: row.model_version ?? null, homeWon: row.home_won, margin: row.margin, total: row.total,
  }
}

export interface ActualLine {
  min: number | null
  pts: number | null
  reb: number | null
  ast: number | null
}

export type PlayerActual =
  | ({ status: 'played'; source: 'history' | 'box_score' } & ActualLine)
  | { status: 'did_not_play' }
  /** Neither source holds a line: unknown, which is not the same as absent. */
  | { status: 'not_recorded' }

const reported = (value: string | undefined): number | null => {
  if (value === undefined || value.trim() === '') return null
  const n = Number(value)
  return Number.isFinite(n) ? n : null
}

export function actualFor(
  athleteId: string,
  gameId: string,
  history: PlayerHistoryArtifact | null,
  box: GameBoxScore | null,
): PlayerActual {
  const row = history?.players[`espn:${athleteId}`]?.observations.find((o) => o.game_id === gameId)
  if (row) return { status: 'played', source: 'history', min: row.minutes, pts: row.pts, reb: row.reb, ast: row.ast }
  const line = box?.gameId === gameId ? box.teams.flatMap((t) => t.players).find((p) => p.id === athleteId) : undefined
  if (!line) return { status: 'not_recorded' }
  if (line.didNotPlay) return { status: 'did_not_play' }
  const actual = { min: reported(line.stats.MIN), pts: reported(line.stats.PTS), reb: reported(line.stats.REB), ast: reported(line.stats.AST) }
  return Object.values(actual).every((v) => v === null)
    ? { status: 'not_recorded' }
    : { status: 'played', source: 'box_score', ...actual }
}

export interface ComparedEstimate {
  player: PublicPlayer
  actual: PlayerActual
}

export interface PlayerComparisonView {
  issuedAt: string
  rows: ComparedEstimate[]
}

/** Null unless a saved pre-game snapshot matches this archived game's teams and timing. */
export function savedPlayerComparison(
  game: ArchiveGame,
  saved: SavedPlayerForecast | null,
  history: PlayerHistoryArtifact | null,
  box: GameBoxScore | null,
): PlayerComparisonView | null {
  const snapshot: PublicGame | undefined = saved?.game
  if (!snapshot || snapshot.game_id !== game.id || snapshot.home !== game.home || snapshot.away !== game.away
    || !(Date.parse(snapshot.timing.issued_at_utc) < Date.parse(game.date))) return null
  return {
    issuedAt: snapshot.timing.issued_at_utc,
    rows: snapshot.players.map((player) => ({ player, actual: actualFor(player.athlete_id, game.id, history, box) })),
  }
}
