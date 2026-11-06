/**
 * A team's current roster, as ESPN publishes it.
 *
 * Read in the browser, on selection, from the host `espnLive.ts` already uses.
 * The game route is static with no revalidation timer (see its comment), and a
 * server fetch here would put that route on a clock. Nothing is stored.
 *
 * This is team membership only. It says nothing about who starts, is active, or
 * played in any game, and a historical game log is never used to fill it.
 */

import { providerId } from './athleteIdentity'

const TEAMS = 'https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/teams'
const TIMEOUT_MS = 8_000

export interface RosterPlayer {
  id: string
  name: string
  position: string | null
}

export type TeamRoster =
  | { status: 'available'; players: RosterPlayer[]; retrievedAt: string | null; season: string | null }
  | { status: 'unavailable' }

const record = (value: unknown): Record<string, unknown> | null =>
  typeof value === 'object' && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : null
const text = (value: unknown): string | null =>
  typeof value === 'string' && value.trim() ? value.trim() : null

/** Pure. A roster for any other team, or with no usable athlete, is unavailable. */
export function parseRoster(payload: unknown, espnTeamId: string): TeamRoster {
  const root = record(payload)
  const team = record(root?.team)
  if (!root || !team || String(team.id) !== espnTeamId || !Array.isArray(root.athletes)) return { status: 'unavailable' }
  const seen = new Set<string>()
  const players: RosterPlayer[] = []
  for (const raw of root.athletes) {
    const athlete = record(raw)
    const id = providerId(athlete?.id)
    const name = text(athlete?.displayName)
    if (!id || !name || seen.has(id)) continue
    seen.add(id)
    players.push({ id, name, position: text(record(athlete?.position)?.abbreviation) })
  }
  if (!players.length) return { status: 'unavailable' }
  players.sort((a, b) => a.name.localeCompare(b.name))
  const stamp = text(root.timestamp)
  return {
    status: 'available', players,
    retrievedAt: stamp && Number.isFinite(Date.parse(stamp)) ? stamp : null,
    season: text(record(root.season)?.displayName),
  }
}

export async function fetchTeamRoster(espnTeamId: string): Promise<TeamRoster> {
  try {
    const response = await fetch(`${TEAMS}/${encodeURIComponent(espnTeamId)}/roster`, {
      headers: { Accept: 'application/json' },
      signal: AbortSignal.timeout(TIMEOUT_MS),
    })
    return response.ok ? parseRoster(await response.json(), espnTeamId) : { status: 'unavailable' }
  } catch {
    return { status: 'unavailable' }
  }
}

/** Player research with the other team preselected and the game carried along. */
export function rosterPlayerHref(athleteId: string, opponent: string, gameId: string): string {
  return `/players/espn/${athleteId}?vs=${encodeURIComponent(opponent)}&from=${encodeURIComponent(gameId)}`
}
