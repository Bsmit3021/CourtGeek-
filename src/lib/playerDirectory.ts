/**
 * The directory's statistics: per-game averages over each player's published
 * appearances, up to twenty. Descriptive arithmetic over completed games —
 * no model and no probability. A missing value is left out of its own average,
 * never counted as zero.
 */

// Types only from the artifact readers: they reach node:fs, and the directory
// sorts in the browser.
import type { PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import type { SlatePlayer } from './allPlayersToday'
import { hitRate, PROPS, summarize, type HitRate, type PropKey } from './propObservation'

/** Matches the published contract's widest window; a test holds them equal. */
export const DIRECTORY_WINDOW = 20

export interface StatForm {
  average: number | null
  /** Appearances that published this statistic. */
  sample: number
}

export interface PlayerForm {
  /** Appearances averaged, at most {@link DIRECTORY_WINDOW}. */
  games: number
  /** Appearances this season, which may exceed `games`. */
  completed: number
  min: StatForm
  pts: StatForm
  reb: StatForm
  ast: StatForm
  /** Past games over the posted line; null where no line is posted. */
  over: Record<PropKey, HitRate | null>
}

/** A catalog player who is not on the shown slate: no game, line or status. */
export interface OffSlatePlayer {
  athleteId: string
  name: string
  /** Current roster team; null when no current listing says. */
  team: string | null
  position: string | null
  /** Team in the latest recorded game, which may predate a move. */
  lastTeam: string | null
}

export type DirectoryPlayer = SlatePlayer | OffSlatePlayer
export const isOnSlate = (player: DirectoryPlayer): player is SlatePlayer => 'markets' in player

export function playerForm(player: { athleteId: string; markets?: SlatePlayer['markets'] }, history: PlayerHistoryArtifact | null): PlayerForm {
  const entry = history?.players[`espn:${player.athleteId}`]
  const rows = entry?.observations.slice(-DIRECTORY_WINDOW) ?? []
  const form = (values: Array<number | null>): StatForm => {
    const { average, sample } = summarize(values)
    return { average, sample }
  }
  return {
    games: rows.length,
    completed: entry?.completed_observations ?? 0,
    min: form(rows.map((row) => row.minutes)),
    pts: form(rows.map((row) => row.pts)),
    reb: form(rows.map((row) => row.reb)),
    ast: form(rows.map((row) => row.ast)),
    over: Object.fromEntries(PROPS.map(({ key }) => {
      const line = player.markets?.[key].line ?? null
      return [key, line === null ? null : hitRate(rows.map((row) => row[key]), line)]
    })) as Record<PropKey, HitRate | null>,
  }
}

export function directoryForms(
  players: ReadonlyArray<DirectoryPlayer>,
  history: PlayerHistoryArtifact | null,
): Record<string, PlayerForm> {
  return Object.fromEntries(players.map((player) => [player.athleteId,
    playerForm({ athleteId: player.athleteId, markets: isOnSlate(player) ? player.markets : undefined }, history)]))
}

export type SortKey = 'role' | 'name' | 'min' | 'pts' | 'reb' | 'ast' | 'games'
export interface Sort { key: SortKey; descending: boolean }

/**
 * `role` keeps the published prominence order: the given order, or `roleRank`
 * when lists are merged. Otherwise a player with no value sorts last in either
 * direction, and ties fall back to name.
 */
export function sortPlayers<T extends { athleteId: string; name: string }>(
  players: ReadonlyArray<T>,
  forms: Record<string, PlayerForm>,
  { key, descending }: Sort,
  roleRank?: Record<string, number>,
): T[] {
  if (key === 'role') {
    return roleRank ? [...players].sort((a, b) => (roleRank[a.athleteId] ?? Infinity) - (roleRank[b.athleteId] ?? Infinity)) : [...players]
  }
  const byName = (a: T, b: T) => a.name.localeCompare(b.name) || a.athleteId.localeCompare(b.athleteId)
  if (key === 'name') return [...players].sort((a, b) => (descending ? -byName(a, b) : byName(a, b)))
  const value = (player: T) => {
    const form = forms[player.athleteId]
    if (!form) return null
    return key === 'games' ? form.games : form[key].average
  }
  return [...players].sort((a, b) => {
    const x = value(a), y = value(b)
    if (x === null || y === null) return x === y ? byName(a, b) : x === null ? 1 : -1
    return (descending ? y - x : x - y) || byName(a, b)
  })
}
