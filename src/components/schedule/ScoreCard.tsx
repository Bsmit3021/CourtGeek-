import Link from 'next/link'

import { LiveBadge } from '@/components/live/LiveBadge'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import type { GameForecast } from '@/lib/artifacts'
import { boxscoreHref, periodLabel, type LiveScore } from '@/lib/espnLive'
import { gameTime, pct } from '@/lib/format'

export type ScorePhase = 'live' | 'upcoming' | 'final'

/** Live, upcoming or final. A postponed game (post, not completed) is upcoming. */
export function scorePhase(live?: LiveScore): ScorePhase {
  if (live?.state === 'in') return 'live'
  if (live?.state === 'post' && live.completed) return 'final'
  return 'upcoming'
}

/**
 * The Games page scoreboard card: away over home, a score column, the tip
 * time in the header. Scores show only once ESPN reports the game in play or
 * final; before that the column shows the pre-game win probability, never a
 * placeholder 0. The whole card opens the match detail.
 */
export function ScoreCard({ game, live }: { game: GameForecast; live?: LiveScore }) {
  const phase = scorePhase(live)
  const scored = phase !== 'upcoming' && live!.homeScore !== null && live!.awayScore !== null
  const clock = phase === 'live' ? [periodLabel(live!.period), live!.displayClock].filter(Boolean).join(' · ') : ''
  const day = new Date(game.date_utc).toLocaleDateString('en-US', { month: 'numeric', day: 'numeric', timeZone: 'America/New_York' })
  const box = boxscoreHref(game.game_id, live)
  const awayWon = phase === 'final' && scored && live!.awayScore! > live!.homeScore!
  const homeWon = phase === 'final' && scored && live!.homeScore! > live!.awayScore!

  return (
    <div className="flex min-w-0 flex-col gap-2">
      <Link href={`/games/${game.game_id}`} data-phase={phase}
        className="card block p-4 transition-colors hover:bg-[var(--card-hover)]"
        aria-label={`${game.away.name} at ${game.home.name}, ${gameTime(game.date_utc)} — match detail`}>
        <div className="mb-3 flex items-center justify-between gap-2">
          <span className="rounded-full border border-[var(--border-color)] px-3 py-1 font-numeric text-[11px] text-[var(--text-secondary)]">
            {day} · {gameTime(game.date_utc)}
          </span>
          {phase === 'live' ? (
            <span className="flex items-center gap-2"><LiveBadge />
              {clock ? <span className="font-numeric text-[11px] text-[var(--text-secondary)]">{clock}</span> : null}
            </span>
          ) : phase === 'final' ? <span className="eyebrow text-[var(--text-secondary)]">Final</span> : null}
        </div>
        <Row team={game.away} score={scored ? live!.awayScore : null} prob={1 - game.p_home} dim={homeWon} />
        <div className="my-2 border-t border-[var(--border-color)]" />
        <Row team={game.home} score={scored ? live!.homeScore : null} prob={game.p_home} dim={awayWon} />
      </Link>
      {box ? (
        <Link href={box} prefetch={false} data-boxscore-link
          className="flex min-h-[44px] items-center justify-center rounded-full border border-[var(--border-color)] px-4 text-xs text-[var(--text-primary)] transition-colors hover:border-[var(--border-hover)]">
          Boxscore
        </Link>
      ) : null}
    </div>
  )
}

function Row({ team, score, prob, dim }: { team: GameForecast['home']; score: number | null; prob: number; dim: boolean }) {
  return (
    <div className={`flex items-center gap-3 py-1 ${dim ? 'opacity-60' : ''}`}>
      <TeamLogo logo={team.logo} abbreviation={team.abbreviation} name={team.name} size={34} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm text-[var(--text-primary)]">{team.name}</p>
        <p className="font-numeric text-[11px] text-[var(--text-tertiary)]">{team.abbreviation} · Win {pct(prob, 0)}</p>
      </div>
      {score !== null
        ? <span className="numeric shrink-0 text-xl text-[var(--text-primary)]" data-score>{score}</span>
        : <span className="shrink-0 font-numeric text-xs text-[var(--text-tertiary)]" data-score="pending">—</span>}
    </div>
  )
}
