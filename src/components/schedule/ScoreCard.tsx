import Link from 'next/link'

import { LiveBadge } from '@/components/live/LiveBadge'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import type { GameForecast } from '@/lib/artifacts'
import { boxscoreHref, periodLabel, type LiveScore } from '@/lib/espnLive'
import { gameTime, pct } from '@/lib/format'
import { scorePhase, STATUS_LABEL, type GameStatus } from '@/lib/gameStatus'
import { cn } from '@/lib/utils'

export { scorePhase, type ScorePhase } from '@/lib/gameStatus'

/**
 * The compact game card used by Today and Games: tip time and state in the
 * header, away over home, a score column. Scores show only once ESPN reports
 * the game in play or final; before that the column shows a dash beside the
 * pre-game win probability, never a placeholder 0. The state is always a word.
 * The whole card opens the match detail.
 */
export function ScoreCard({ game, live, status }: {
  game: GameForecast
  live?: LiveScore
  /** Defaults to what the scoreboard row alone supports. */
  status?: GameStatus
}) {
  const phase = scorePhase(live)
  const state: GameStatus = status ?? phase
  const scored = phase !== 'upcoming' && live!.homeScore !== null && live!.awayScore !== null
  const clock = phase === 'live' ? [periodLabel(live!.period), live!.displayClock].filter(Boolean).join(' · ') : ''
  const box = boxscoreHref(game.game_id, live)
  const awayWon = phase === 'final' && scored && live!.awayScore! > live!.homeScore!
  const homeWon = phase === 'final' && scored && live!.homeScore! > live!.awayScore!
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      {/* Named by what it shows, so a screen reader hears the win chances too and a
          spoken command can use any of the visible words. */}
      <Link href={`/games/${game.game_id}`} prefetch={false} data-phase={phase} data-status={state} data-game-id={game.game_id}
        className="card block flex-1 p-3 transition-colors hover:bg-[var(--card-hover)]">
        <div className="mb-1.5 flex min-h-[20px] flex-wrap items-center justify-between gap-x-2 gap-y-1">
          <span className="font-numeric text-[11px] text-[var(--text-secondary)]">{gameTime(game.date_utc)}</span>
          {state === 'live' ? (
            <span className="flex items-center gap-1.5"><LiveBadge />
              {clock ? <span className="font-numeric text-[11px] text-[var(--text-primary)]">{clock}</span> : null}
            </span>
          ) : (
            <span className={cn('text-[10px] font-semibold uppercase tracking-[0.08em]',
              state === 'final' ? 'text-[var(--text-primary)]' : 'text-[var(--text-secondary)]')}>
              {STATUS_LABEL[state]}
            </span>
          )}
        </div>
        <Row team={game.away} score={scored ? live!.awayScore : null} prob={1 - game.p_home} lost={homeWon} won={awayWon} />
        <span className="sr-only"> at </span>
        <Row team={game.home} score={scored ? live!.homeScore : null} prob={game.p_home} lost={awayWon} won={homeWon} />
        <span className="sr-only"> Match detail</span>
      </Link>
      {box ? (
        <Link href={box} prefetch={false} data-boxscore-link
          className="flex min-h-[44px] items-center justify-center rounded-md border border-[var(--border-color)] px-3 text-xs text-[var(--text-primary)] transition-colors hover:border-[var(--border-hover)]">
          Boxscore
        </Link>
      ) : null}
    </div>
  )
}

function Row({ team, score, prob, lost, won }: { team: GameForecast['home']; score: number | null; prob: number; lost: boolean; won: boolean }) {
  // The loser steps back by ink and weight; fading the row would cost contrast.
  const ink = lost ? 'text-[var(--text-secondary)]' : 'text-[var(--text-primary)]'
  return (
    <div className="flex items-center gap-2 py-1">
      <TeamLogo logo={team.logo} abbreviation={team.abbreviation} name={team.name} size={26} decorative />
      <div className="min-w-0 flex-1">
        <p className={cn('break-words text-[13px] leading-snug', ink, lost ? '' : 'font-medium')}>{team.name}</p>
        <p className="font-numeric text-[10px] text-[var(--text-tertiary)]">{team.abbreviation} · Win {pct(prob, 0)}</p>
      </div>
      {score !== null
        ? <span className={cn('numeric shrink-0 text-lg', ink)} data-score>{score}</span>
        : <span className="shrink-0 font-numeric text-xs text-[var(--text-tertiary)]" data-score="pending">—</span>}
      {won ? <span className="sr-only"> winner</span> : null}
    </div>
  )
}
