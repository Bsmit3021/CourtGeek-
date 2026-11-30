/**
 * A team's observed regular-season results from the published season archive: per-game
 * averages over final scores, and home and away records. Nothing here is modelled, and a
 * missing or inconsistent row reads as unpublished rather than as zeros.
 */

import type { SeasonFile } from './history'

export interface TeamPerformance {
  games: number
  wins: number
  losses: number
  pointsFor: number
  pointsAgainst: number
  /** Average points scored minus allowed. */
  margin: number
  home: { wins: number; losses: number }
  away: { wins: number; losses: number }
  /** Tip-off of this team's latest game in the archive. */
  through: string | null
}

const REGULAR_SEASON = 2

export function teamPerformance(file: SeasonFile | null, teamId: number): TeamPerformance | null {
  const row = file?.standings.find((entry) => entry.team_id === teamId)
  if (!file || !row || !(row.played > 0) || row.wins + row.losses !== row.played) return null
  const values = [row.points_for, row.points_against, row.home_wins, row.home_losses, row.away_wins, row.away_losses]
  if (!values.every(Number.isFinite)) return null
  const through = file.games
    .filter((game) => game.type === REGULAR_SEASON && (game.home_id === teamId || game.away_id === teamId))
    .reduce<string | null>((latest, game) => (!latest || Date.parse(game.date) > Date.parse(latest) ? game.date : latest), null)
  return {
    games: row.played, wins: row.wins, losses: row.losses,
    pointsFor: row.points_for / row.played,
    pointsAgainst: row.points_against / row.played,
    margin: (row.points_for - row.points_against) / row.played,
    home: { wins: row.home_wins, losses: row.home_losses },
    away: { wins: row.away_wins, losses: row.away_losses },
    through,
  }
}
