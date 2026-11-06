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
  expertPoints: number
  team: string | null
  teamName: string | null
  gamesPlayed: number
  /** Null only when no qualifying game exists. Never zero in its place. */
  pts: number | null
  reb: number | null
  ast: number | null
  teamWins: number | null
  teamLosses: number | null
}
export interface MvpRankingSource {
  publisher: string
  url: string
  publishedOn: string
  pointsLabel: string
}
export interface MvpWatchlist {
  season: number
  rankingSource: MvpRankingSource
  statisticsSource: string
  asOf: string | null
  contenders: MvpContender[]
}

const count = (value: unknown) => Number.isInteger(value) && (value as number) >= 0
const stat = (value: unknown) => typeof value === 'number' && Number.isFinite(value) && value >= 0

/** Pure. Carries no image: portraits go through `permittedAthleteImage`. */
export function parseMvpWatchlist(raw: unknown): MvpWatchlist | null {
  const root = raw as Record<string, any> | null
  if (!root || typeof root !== 'object' || root.schema_version !== 2 || !Number.isInteger(root.season) || typeof root.statistics_source !== 'string' || !Array.isArray(root.contenders) || root.contenders.length !== 5) return null
  const source = root.ranking_source
  if (!source || typeof source.publisher !== 'string' || typeof source.url !== 'string' || !source.url.startsWith('https://www.espn.com/') ||
      typeof source.published_on !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(source.published_on) || typeof source.points_label !== 'string') return null
  const asOf = typeof root.as_of === 'string' && Number.isFinite(Date.parse(root.as_of)) ? root.as_of : null
  const seen = new Set<string>()
  const contenders: MvpContender[] = []
  for (const [index, c] of root.contenders.entries()) {
    if (c?.rank !== index + 1 || typeof c.athlete_id !== 'string' || !/^\d+$/.test(c.athlete_id) || seen.has(c.athlete_id) ||
        typeof c.name !== 'string' || !c.name || !count(c.expert_points) || !count(c.games_played)) return null
    const stats = [c.pts, c.reb, c.ast]
    if (c.games_played > 0 ? !stats.every(stat) : !stats.every(v => v === null)) return null
    let team = null
    if (c.team_abbreviation !== null) {
      team = opponentByAbbreviation(c.team_abbreviation)
      if (!team || c.team_abbreviation !== team.abbreviation || !count(c.team_wins) || !count(c.team_losses)) return null
    }
    seen.add(c.athlete_id)
    contenders.push({
      rank: c.rank, athleteId: c.athlete_id, name: c.name, expertPoints: c.expert_points,
      team: team?.abbreviation ?? null, teamName: team?.name ?? null, gamesPlayed: c.games_played,
      pts: c.pts, reb: c.reb, ast: c.ast, teamWins: team ? c.team_wins : null, teamLosses: team ? c.team_losses : null,
    })
  }
  if (contenders.some(c => c.gamesPlayed > 0) && !asOf) return null
  return {
    season: root.season, statisticsSource: root.statistics_source, asOf, contenders,
    rankingSource: { publisher: source.publisher, url: source.url, publishedOn: source.published_on, pointsLabel: source.points_label },
  }
}

export function getMvpWatchlist(file = FILE): MvpWatchlist | null {
  try {
    return parseMvpWatchlist(JSON.parse(fs.readFileSync(file, 'utf8')))
  } catch {
    return null
  }
}
