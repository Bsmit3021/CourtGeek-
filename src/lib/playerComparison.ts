/**
 * One side of a player comparison, assembled from what is already published.
 *
 * Server-side. Every statistic comes from the module that already defines it:
 * averages from `playerDirectory`, trends and consistency from `playerTrends`,
 * estimates from `playerProjection`. Both sides are built by the same code, so
 * they share one definition; what differs between them (sample, dates, trend
 * window, projected game) is reported rather than smoothed over.
 */

import type { GameForecast } from './artifacts'
import type { PublicResult } from './betaForecastSchema'
import type { PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import { playerForm, type PlayerForm } from './playerDirectory'
import { selectPlayerProjection, type PlayerProjectionView } from './playerProjection'
import { analyzeHistory, TREND_MAX_GAMES, type StatTrend, type TrendStat } from './playerTrends'
import type { SearchPlayer } from './todaySearch'

export interface ComparedGame {
  gameId: string
  dateUtc: string
  opponent: string | null
  home: boolean | null
  min: number | null
  pts: number | null
  reb: number | null
  ast: number | null
}

export interface ScheduledGame {
  gameId: string
  dateUtc: string
  opponent: string
  home: boolean
}

export interface ComparedPlayer {
  id: string
  name: string
  position: string | null
  /** Current roster team; null when no current listing says. */
  team: string | null
  /** Team in the latest recorded game, which may predate a move. */
  lastTeam: string | null
  /** The latest appearances, at most twenty, oldest first. */
  games: ComparedGame[]
  /** Appearances this season, which may exceed `games.length`. */
  completed: number
  didNotPlay: number
  form: PlayerForm
  trends: Record<TrendStat, StatTrend>
  /** Next game of the current team in the published schedule. */
  nextGame: ScheduledGame | null
  projection: PlayerProjectionView
}

export function nextScheduledGame(
  schedule: ReadonlyArray<GameForecast>,
  team: string | null,
  now: Date,
): ScheduledGame | null {
  if (!team) return null
  const next = schedule
    .filter((g) => (g.home.abbreviation === team || g.away.abbreviation === team) && Date.parse(g.date_utc) > now.getTime())
    .sort((a, b) => Date.parse(a.date_utc) - Date.parse(b.date_utc))[0]
  if (!next) return null
  const home = next.home.abbreviation === team
  return { gameId: next.game_id, dateUtc: next.date_utc, opponent: (home ? next.away : next.home).abbreviation, home }
}

export function comparedPlayer(entry: SearchPlayer, sources: {
  history: PlayerHistoryArtifact | null
  schedule: ReadonlyArray<GameForecast>
  forecast: PublicResult
  now: Date
}): ComparedPlayer {
  const published = sources.history?.players[`espn:${entry.id}`]
  const games: ComparedGame[] = (published?.observations.slice(-TREND_MAX_GAMES) ?? []).map((o) => ({
    gameId: o.game_id, dateUtc: o.date_utc, opponent: o.opponent_abbreviation, home: o.home,
    min: o.minutes, pts: o.pts, reb: o.reb, ast: o.ast,
  }))
  const team = entry.currentTeam ?? null
  return {
    id: entry.id,
    name: entry.name,
    position: entry.position ?? null,
    team,
    lastTeam: entry.lastTeam,
    games,
    completed: published?.completed_observations ?? 0,
    didNotPlay: published?.dnp_games ?? 0,
    form: playerForm({ athleteId: entry.id }, sources.history),
    trends: analyzeHistory(games),
    nextGame: nextScheduledGame(sources.schedule, team, sources.now),
    projection: selectPlayerProjection(sources.forecast, entry.id, sources.now),
  }
}

/** Whether the two sets of recent games differ in size or in dates covered. */
export function samplesDiffer(a: ComparedPlayer, b: ComparedPlayer): boolean {
  const key = (p: ComparedPlayer) => `${p.games.length}|${p.games[0]?.dateUtc.slice(0, 10)}|${p.games.at(-1)?.dateUtc.slice(0, 10)}`
  return key(a) !== key(b)
}
