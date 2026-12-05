import type { PublicGame, PublicPlayer } from './betaForecastSchema'
import type { InjuryReportData } from './espn'
import type { LiveScore } from './espnLive'
import { easternDay } from './courtside'
import { nbaDay } from './slate'
import { opponentByAbbreviation } from './matchupOpponents'

/** Today follows CourtGeek's existing 1 AM Eastern rollover. */
export function todaysProjectionGames(games: PublicGame[], now: number | null): PublicGame[] {
  if (now === null) return []
  const day = nbaDay(new Date(now))
  return games.filter(g => Number.isFinite(Date.parse(g.tipoff_utc)) && easternDay(g.tipoff_utc) === day)
}

const OUT = new Set(['out', 'ruled out', 'suspension', 'suspended', 'inactive', 'not with team', 'unavailable', 'out for season', 'out for the season', 'out indefinitely', 'rest', 'not playing'])
const statusKey = (s: string) => s.trim().toLowerCase().replace(/[-_]+/g, ' ').replace(/\s+/g, ' ')
const nameKey = (s: string) => s.trim().toLowerCase().replace(/\s+/g, ' ')

/** Exact provider ID and team; a unique exact name on that team is a fallback only if ESPN omits the ID. */
export function confirmedUnavailable(p: PublicPlayer, game: PublicGame, report: InjuryReportData | null): boolean {
  if (report?.status !== 'available') return false
  const team = opponentByAbbreviation(p.team)
  if (!team) return false
  const entries = report.teams.filter(t => t.teamId === team.espnId || (!t.teamId && t.displayName.toLowerCase() === team.name.toLowerCase())).flatMap(t => t.entries)
  const byId = entries.filter(e => e.athleteId === p.athlete_id)
  const matching = byId.length ? byId : entries.filter(e => !e.athleteId && nameKey(e.player) === nameKey(p.name)
    && game.players.filter(other => other.team === p.team && nameKey(other.name) === nameKey(p.name)).length === 1)
  // Conflicting entries cannot establish a definitive absence.
  return matching.length > 0 && matching.every(e => OUT.has(statusKey(e.status)))
}

export function postponedProjectionGame(game: PublicGame, scores: LiveScore[] | null): boolean {
  return !!scores?.some(s => s.id === game.game_id && s.state === 'post' && !s.completed)
}
