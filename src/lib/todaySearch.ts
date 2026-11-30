/**
 * Today's search over data already published with the site: the thirty
 * franchises, the daily roster index and the player-history artifact. It never
 * calls ESPN.
 */

import { MATCHUP_OPPONENTS, OPPONENT_ALIASES } from './matchupOpponents'

export interface SearchPlayer {
  id: string
  name: string
  shortName: string | null
  /** Team in the player's latest published game, which may predate a move. */
  lastTeam: string | null
  /** From the roster index only. The sole source of a "current" team. */
  currentTeam?: string | null
  position?: string | null
}

export type SearchResult =
  | { kind: 'team'; key: string; label: string; detail: string; href: string }
  | { kind: 'player'; key: string; label: string; detail: string; href: string }

export const SEARCH_RESULT_LIMIT = 8

/** Case and accents fold, so "jokic" finds "Jokić". */
const fold = (value: string): string =>
  value.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/\s+/g, ' ').trim()

/** Lower is better. Null is no match. */
function score(query: string, text: string): number | null {
  const value = fold(text)
  if (value === query) return 0
  if (value.startsWith(query)) return 1
  if (value.split(' ').some(word => word.startsWith(query))) return 2
  return value.includes(query) ? 3 : null
}
const best = (query: string, texts: Array<string | null>): number | null => {
  const scores = texts.flatMap(text => {
    const s = text ? score(query, text) : null
    return s === null ? [] : [s]
  })
  return scores.length ? Math.min(...scores) : null
}

/** A roster from another season says nothing about now, so its team is withheld. */
function playerDetail(player: SearchPlayer, rosterSeasonCurrent: boolean): string {
  if (player.currentTeam && rosterSeasonCurrent) return `Roster: ${player.currentTeam}${player.position ? ` · ${player.position}` : ''}`
  return player.lastTeam ? `Last game: ${player.lastTeam}` : 'Team unavailable'
}

/** Age past which the index is disclosed as possibly out of date. */
export const ROSTER_STALE_AFTER_MS = 7 * 24 * 3_600_000

const playerRank = (query: string, player: SearchPlayer) => best(query, [player.name, player.shortName])

/** Players only, best match first then by name, for choosing a player. */
export function searchPlayerCatalog(rawQuery: string, players: ReadonlyArray<SearchPlayer>, limit = SEARCH_RESULT_LIMIT): SearchPlayer[] {
  const query = fold(rawQuery)
  if (!query) return []
  return players
    .flatMap(player => { const rank = playerRank(query, player); return rank === null ? [] : [{ rank, player }] })
    .sort((a, b) => a.rank - b.rank || a.player.name.localeCompare(b.player.name) || a.player.id.localeCompare(b.player.id))
    .slice(0, limit)
    .map(row => row.player)
}

export function searchTodayIndex(rawQuery: string, players: SearchPlayer[], rosterSeasonCurrent = true): SearchResult[] {
  const query = fold(rawQuery)
  if (!query) return []
  const ranked: Array<{ rank: number; result: SearchResult }> = []
  for (const team of MATCHUP_OPPONENTS) {
    const aliases = Object.entries(OPPONENT_ALIASES).filter(([, code]) => code === team.abbreviation).map(([alias]) => alias)
    /* An abbreviation is matched whole or as a prefix, never mid-string. */
    const code = [team.abbreviation, ...aliases].some(c => fold(c).startsWith(query)) ? (
      [team.abbreviation, ...aliases].some(c => fold(c) === query) ? 0 : 1
    ) : null
    const name = best(query, [team.name])
    const rank = code === null ? name : name === null ? code : Math.min(code, name)
    if (rank !== null) ranked.push({ rank, result: {
      kind: 'team', key: `team:${team.abbreviation}`, label: team.name, detail: team.abbreviation, href: `/teams/${team.abbreviation}`,
    } })
  }
  for (const player of players) {
    const rank = playerRank(query, player)
    if (rank !== null) ranked.push({ rank, result: {
      kind: 'player', key: `player:${player.id}`, label: player.name,
      detail: playerDetail(player, rosterSeasonCurrent),
      href: `/players/espn/${encodeURIComponent(player.id)}`,
    } })
  }
  return ranked
    .sort((a, b) => a.rank - b.rank || (a.result.kind === b.result.kind ? 0 : a.result.kind === 'team' ? -1 : 1) || a.result.label.localeCompare(b.result.label))
    .slice(0, SEARCH_RESULT_LIMIT)
    .map(row => row.result)
}
