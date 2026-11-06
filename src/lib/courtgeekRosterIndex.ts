/**
 * Reading the published roster index (`backend/scripts/build_roster_index.py`).
 * Server-only. Anything off-contract reads as absent, so search falls back to
 * player history and never shows a team it cannot back.
 */

import fs from 'node:fs'
import path from 'node:path'
import { MATCHUP_OPPONENTS, teamAbbreviationForEspnId } from './matchupOpponents'
import { currentSeason } from './standings'
import { ROSTER_STALE_AFTER_MS, type SearchPlayer } from './todaySearch'

const FILE = path.join(process.cwd(), 'backend', 'data', 'courtgeek', 'roster_index.json')
const FIELDS = ['athlete_id', 'name', 'team_espn_id', 'team_abbreviation', 'position']

export interface RosterRow {
  id: string
  name: string
  team: string
  position: string | null
}
export interface RosterIndex {
  season: number
  retrievedAt: string
  players: RosterRow[]
}

/** Pure. Null for anything but a whole, valid snapshot. */
export function parseRosterIndex(raw: unknown): RosterIndex | null {
  const root = raw as Record<string, unknown> | null
  if (!root || typeof root !== 'object' || root.schema_version !== 1 || !Number.isInteger(root.season) ||
      typeof root.retrieved_at !== 'string' || !Number.isFinite(Date.parse(root.retrieved_at)) ||
      JSON.stringify(root.fields) !== JSON.stringify(FIELDS) || !Array.isArray(root.players)) return null
  const seen = new Set<string>()
  const teams = new Set<string>()
  const players: RosterRow[] = []
  for (const row of root.players) {
    if (!Array.isArray(row) || row.length !== FIELDS.length) return null
    const [id, name, teamId, team, position] = row
    if (typeof id !== 'string' || !/^\d+$/.test(id) || seen.has(id) || typeof name !== 'string' || !name ||
        typeof teamId !== 'string' || teamAbbreviationForEspnId(teamId) !== team) return null
    seen.add(id)
    teams.add(teamId)
    players.push({ id, name, team, position: typeof position === 'string' ? position : null })
  }
  if (teams.size !== 30) return null
  return { season: root.season as number, retrievedAt: root.retrieved_at, players }
}

export function getRosterIndex(file = FILE): RosterIndex | null {
  try {
    return parseRosterIndex(JSON.parse(fs.readFileSync(file, 'utf8')))
  } catch {
    return null
  }
}

export interface RosterIdentity {
  name: string
  /** Null when the snapshot is another season's: it says nothing about now. */
  listing: { abbreviation: string; teamName: string; position: string | null; stale: boolean } | null
  season: number
  retrievedAt: string
}

/** Pure. A roster row is membership only, never participation. */
export function rosterIdentity(index: RosterIndex | null, id: string, now: Date): RosterIdentity | null {
  const row = index?.players.find(player => player.id === id)
  if (!index || !row) return null
  const teamName = MATCHUP_OPPONENTS.find(team => team.abbreviation === row.team)?.name
  return {
    name: row.name, season: index.season, retrievedAt: index.retrievedAt,
    listing: index.season === currentSeason(now) && teamName ? {
      abbreviation: row.team, teamName, position: row.position,
      stale: now.getTime() - Date.parse(index.retrievedAt) > ROSTER_STALE_AFTER_MS,
    } : null,
  }
}

/**
 * One row per ESPN ID: the roster supplies current team and position, history
 * supplies its short name and last game, and history-only players stay findable.
 */
export function mergeSearchPlayers(history: SearchPlayer[], roster: RosterIndex | null): SearchPlayer[] {
  const merged = new Map(history.map(player => [player.id, player]))
  for (const row of roster?.players ?? []) {
    const known = merged.get(row.id)
    merged.set(row.id, {
      id: row.id, name: row.name, shortName: known?.shortName ?? null, lastTeam: known?.lastTeam ?? null,
      currentTeam: row.team, position: row.position,
    })
  }
  return [...merged.values()]
}
