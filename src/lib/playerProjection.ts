/**
 * One player's published next-game estimates, read from the same strictly
 * validated public forecast that `/forecast` renders. Nothing is computed,
 * rounded into a different meaning or filled in: a withheld value stays absent
 * and says why.
 */

import type { Cell, PublicGame, PublicPlayer, PublicResult } from './betaForecastSchema'

/** Older than this, the publication itself is disclosed as possibly out of date. */
export const PROJECTION_STALE_AFTER_MS = 36 * 3_600_000

/**
 * When estimates appear. The publisher issues a game only once it is within 14
 * hours of tip-off, and only when a run succeeds, so neither is promised.
 */
export const PROJECTION_TIMING =
  'Player projections generally appear within 14 hours of tip-off, subject to successful publication.'

export type PlayerProjectionView =
  | { status: 'unavailable'; reason: 'not_published' | 'not_listed' }
  | {
    /** `started`: tip-off has passed, so these are not next-game estimates. */
    status: 'upcoming' | 'started'
    game: Pick<PublicGame, 'game_id' | 'fixture' | 'tipoff_utc' | 'timing'>
    player: PublicPlayer
    publishedAt: string
    outdated: boolean
  }

/** The earliest game still ahead; failing that, the most recent one listed. */
export function selectPlayerProjection(result: PublicResult, athleteId: string, now: Date): PlayerProjectionView {
  if (result.status !== 'ok') return { status: 'unavailable', reason: 'not_published' }
  const listed = result.forecast.games
    .flatMap((game) => game.players.filter((p) => p.athlete_id === athleteId).map((player) => ({ game, player })))
    .sort((a, b) => Date.parse(a.game.tipoff_utc) - Date.parse(b.game.tipoff_utc))
  const ahead = listed.find(({ game }) => Date.parse(game.tipoff_utc) > now.getTime())
  const chosen = ahead ?? listed.at(-1)
  if (!chosen) return { status: 'unavailable', reason: 'not_listed' }
  const { game, player } = chosen
  return {
    status: ahead ? 'upcoming' : 'started',
    game: { game_id: game.game_id, fixture: game.fixture, tipoff_utc: game.tipoff_utc, timing: game.timing },
    player,
    publishedAt: result.forecast.generated_at_utc,
    outdated: now.getTime() - Date.parse(result.forecast.generated_at_utc) > PROJECTION_STALE_AFTER_MS,
  }
}

/** The publisher's reason code in plain words. */
export function withheldReason(code: string | null | undefined): string {
  if (!code) return 'Not published'
  if (code.includes('insufficient_history')) return 'Not enough recent games'
  if (code.includes('history_gap')) return 'Gap in recent game records'
  if (code.includes('window_unusable')) return 'Recent game records cannot be used'
  if (code.includes('opponent_history')) return 'Opponent data is out of date'
  if (code.includes('no_history')) return 'No game history'
  return 'Held back by the publisher'
}

export const cellRange = (cell: Cell): { lower: number; upper: number } | null =>
  cell.intervals?.status === 'predicted' ? cell.intervals.levels['0.8'] : null
