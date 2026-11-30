/**
 * Trending Players: who on a slate has moved most, window over window, by the
 * rules in `playerTrends.ts`. Historical results only — no sportsbook line, no
 * availability judgement and no prediction enters the ranking.
 *
 * Eligible: a roster-listed player of a team on the slate whose history meets
 * the trend requirement for that statistic.
 *
 * Order, within one statistic and direction: larger change first (further from
 * zero), then more games per window, then higher recent average, then name,
 * then athlete id.
 */

// Types only from the artifact readers: they reach node:fs, and the section
// that renders these runs in the browser.
import type { PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import type { RosterIndex } from './courtgeekRosterIndex'
import { analyzeStat, TREND_STATS, type TrendStat } from './playerTrends'

export const TRENDING_PLAYERS_LIMIT = 5

export interface TrendingPlayer {
  athleteId: string
  name: string
  team: string
  change: number
  recentAverage: number
  previousAverage: number
  window: number
  /** The whole sample, oldest first, for the sparkline. */
  values: number[]
  /** Date of the latest appearance in the sample. */
  lastPlayed: string
}

export interface TrendingStat {
  /** Roster-listed players on the slate's teams, and those who qualify. */
  listed: number
  eligible: number
  /** All who qualify in each class, which may exceed the rows listed. */
  counts: { improving: number; stable: number; declining: number }
  improving: TrendingPlayer[]
  declining: TrendingPlayer[]
}

export type TrendingByStat = Record<TrendStat, TrendingStat>

const order = (a: TrendingPlayer, b: TrendingPlayer) =>
  Math.abs(b.change) - Math.abs(a.change) || b.window - a.window || b.recentAverage - a.recentAverage
  || a.name.localeCompare(b.name) || a.athleteId.localeCompare(b.athleteId)

export function selectTrendingPlayers(
  teams: ReadonlySet<string>,
  roster: RosterIndex | null,
  history: PlayerHistoryArtifact | null,
  limit = TRENDING_PLAYERS_LIMIT,
): TrendingByStat {
  const listed = roster?.players.filter((player) => teams.has(player.team)) ?? []
  return Object.fromEntries(TREND_STATS.map((stat) => {
    const improving: TrendingPlayer[] = []
    const declining: TrendingPlayer[] = []
    let stable = 0
    for (const player of listed) {
      const games = history?.players[`espn:${player.id}`]?.observations ?? []
      const trend = analyzeStat(games, stat)
      if (trend.status === 'insufficient') continue
      if (trend.status === 'stable') { stable += 1; continue }
      ;(trend.status === 'improving' ? improving : declining).push({
        athleteId: player.id, name: player.name, team: player.team,
        change: trend.change, recentAverage: trend.recentAverage, previousAverage: trend.previousAverage,
        window: trend.window, values: trend.values, lastPlayed: games[games.length - 1].date_utc,
      })
    }
    return [stat, {
      listed: listed.length,
      eligible: improving.length + declining.length + stable,
      counts: { improving: improving.length, stable, declining: declining.length },
      improving: improving.sort(order).slice(0, limit),
      declining: declining.sort(order).slice(0, limit),
    }]
  })) as TrendingByStat
}
