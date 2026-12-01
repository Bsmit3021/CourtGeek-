/**
 * What a game card may truthfully call a game.
 *
 * ESPN's current scoreboard is the only source of live and final states, so a
 * game it does not list is described from the schedule alone. A tip-off that
 * has passed with no scoreboard row is not "upcoming": it is a game whose
 * state this page does not know.
 */

import type { LiveScore } from './espnLive'

export type ScorePhase = 'live' | 'upcoming' | 'final'
export type ScoreboardRead = 'loading' | 'ok' | 'unavailable'
export type GameStatus = ScorePhase | 'postponed' | 'pending' | 'checking' | 'unconfirmed'

/** Live, upcoming or final. A postponed game (post, not completed) is upcoming. */
export function scorePhase(live?: LiveScore): ScorePhase {
  if (live?.state === 'in') return 'live'
  if (live?.state === 'post' && live.completed) return 'final'
  return 'upcoming'
}

/** `now` is null until the page has mounted: a static build cannot know it. */
export function gameStatus(
  live: LiveScore | undefined,
  dateUtc: string,
  now: number | null,
  read: ScoreboardRead,
): GameStatus {
  if (live) return live.state === 'post' && !live.completed ? 'postponed' : scorePhase(live)
  if (now === null) return 'pending'
  if (Date.parse(dateUtc) > now) return 'upcoming'
  return read === 'loading' ? 'checking' : 'unconfirmed'
}

/** The filter and group a status belongs to; null shows under All Games only.
 *  A game is never counted as upcoming before its tip-off has been checked. */
export function statusBucket(status: GameStatus): ScorePhase | null {
  if (status === 'pending' || status === 'checking' || status === 'unconfirmed') return null
  return status === 'live' || status === 'final' ? status : 'upcoming'
}

export const STATUS_LABEL: Record<GameStatus, string> = {
  live: 'Live',
  final: 'Final',
  upcoming: 'Upcoming',
  postponed: 'Postponed',
  pending: 'Checking status',
  checking: 'Checking score',
  unconfirmed: 'Status unavailable',
}
