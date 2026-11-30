/**
 * The published player catalog: every athlete in the roster index or the
 * player history, one row per ESPN id. Server-side (it reads roster rules from
 * a module that touches the filesystem).
 *
 * A current team and position come only from a roster snapshot of this season.
 * An athlete known only from history keeps the team of their latest recorded
 * game, labelled as such.
 */

import { byProminence, prominence, type SlatePlayer } from './allPlayersToday'
import type { PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import { mergeSearchPlayers, type RosterIndex } from './courtgeekRosterIndex'
import type { OffSlatePlayer } from './playerDirectory'
import { currentSeason } from './standings'
import type { SearchPlayer } from './todaySearch'

export const historySearchPlayers = (history: PlayerHistoryArtifact | null): SearchPlayer[] =>
  Object.values(history?.players ?? {}).map((player) => ({
    id: player.identity.athlete_id,
    name: player.identity.display_name,
    shortName: player.identity.short_name,
    lastTeam: player.observations.at(-1)?.team_abbreviation ?? null,
  }))

export function playerCatalog(history: PlayerHistoryArtifact | null, roster: RosterIndex | null, now: Date): SearchPlayer[] {
  const current = !!roster && roster.season === currentSeason(now)
  return mergeSearchPlayers(historySearchPlayers(history), roster)
    .map((player) => (current ? player : { ...player, currentTeam: null, position: null }))
    .sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id))
}

/**
 * Catalog players who are not on the shown slate, and the recent-role order of
 * everyone together (the slate's own rule, so the two lists interleave the
 * same way the slate is ordered).
 */
export function directoryBeyondSlate(
  catalog: ReadonlyArray<SearchPlayer>,
  slate: ReadonlyArray<SlatePlayer>,
  history: PlayerHistoryArtifact | null,
): { offSlate: OffSlatePlayer[]; roleRank: Record<string, number> } {
  const listed = new Set(slate.map((player) => player.athleteId))
  const offSlate: OffSlatePlayer[] = catalog.filter((player) => !listed.has(player.id)).map((player) => ({
    athleteId: player.id, name: player.name, team: player.currentTeam ?? null, position: player.position ?? null,
    lastTeam: player.lastTeam,
  }))
  const ranked = [
    ...slate,
    ...offSlate.map((player) => ({ ...player, prominence: prominence(history?.players[`espn:${player.athleteId}`]?.observations ?? []) }) as unknown as SlatePlayer),
  ].sort(byProminence)
  return { offSlate, roleRank: Object.fromEntries(ranked.map((player, index) => [player.athleteId, index])) }
}
