/**
 * Reading the published MVP watchlist (`backend/scripts/build_mvp_watchlist.py`).
 * Off-contract reads as absent, so the page says unavailable, never guesses.
 */

import fs from 'node:fs'
import path from 'node:path'
import { opponentByAbbreviation } from './matchupOpponents'

const FILE = path.join(process.cwd(), 'backend', 'data', 'courtgeek', 'mvp_watchlist.json')

export interface MvpContender {
  rank: number
  athleteId: string
  name: string
  team: string
  teamName: string
  gamesPlayed: number
  pts: number
  reb: number
  ast: number
  teamWins: number
  teamLosses: number
}
export interface MvpWatchlist {
  status: 'ok' | 'insufficient_data'
  season: number
  source: string
  asOf: string | null
  minGames: number
  minTeamShare: number
  contenders: MvpContender[]
}

const count = (value: unknown) => Number.isInteger(value) && (value as number) >= 0
const stat = (value: unknown) => typeof value === 'number' && Number.isFinite(value) && value >= 0

/** Pure. Carries no image: portraits go through `permittedAthleteImage`. */
export function parseMvpWatchlist(raw: unknown): MvpWatchlist | null {
  const root = raw as Record<string, any> | null
  if (!root || typeof root !== 'object' || root.schema_version !== 1 || !Number.isInteger(root.season) || typeof root.source !== 'string' ||
      !count(root.min_games) || !stat(root.min_team_share) || !Array.isArray(root.contenders)) return null
  const base = { season: root.season as number, source: root.source as string, asOf: typeof root.as_of === 'string' ? root.as_of : null, minGames: root.min_games as number, minTeamShare: root.min_team_share as number }
  if (root.status === 'insufficient_data') return root.contenders.length ? null : { ...base, status: 'insufficient_data', contenders: [] }
  if (root.status !== 'ok' || root.contenders.length !== 5 || !base.asOf || !Number.isFinite(Date.parse(base.asOf))) return null
  const seen = new Set<string>()
  const contenders: MvpContender[] = []
  for (const [index, c] of root.contenders.entries()) {
    const team = opponentByAbbreviation(c?.team_abbreviation)
    if (!team || c.team_abbreviation !== team.abbreviation || c.rank !== index + 1 || typeof c.athlete_id !== 'string' || !/^\d+$/.test(c.athlete_id) || seen.has(c.athlete_id) ||
        typeof c.name !== 'string' || !c.name || !count(c.games_played) || c.games_played < base.minGames || ![c.pts, c.reb, c.ast].every(stat) || !count(c.team_wins) || !count(c.team_losses)) return null
    seen.add(c.athlete_id)
    contenders.push({
      rank: c.rank, athleteId: c.athlete_id, name: c.name, team: team.abbreviation, teamName: team.name, gamesPlayed: c.games_played,
      pts: c.pts, reb: c.reb, ast: c.ast, teamWins: c.team_wins, teamLosses: c.team_losses,
    })
  }
  return { ...base, status: 'ok', contenders }
}

export function getMvpWatchlist(file = FILE): MvpWatchlist | null {
  try {
    return parseMvpWatchlist(JSON.parse(fs.readFileSync(file, 'utf8')))
  } catch {
    return null
  }
}
