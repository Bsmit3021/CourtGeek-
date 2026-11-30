import Link from 'next/link'

import { PredictionTiming } from '@/components/game/PredictionTiming'
import { hasNoEstimate, hasRanges, ProjectionConditions, ProjectionTable } from '@/components/predictions/ProjectionTable'
import { LATE, type PublicGame } from '@/lib/betaForecastSchema'
import { PROJECTION_TIMING } from '@/lib/playerProjection'

/** Published player estimates for one game that has no archived result yet. */
export function GameProjections({ projected, published, tipoff, teams }: {
  /** Null when no estimates are published for this game. */
  projected: PublicGame | null
  /** False when the player publication itself could not be read. */
  published: boolean
  tipoff: string
  /** Away first. */
  teams: Array<{ abbreviation: string; name: string }>
}) {
  return (
    <section id="player-projections" aria-labelledby="player-projections-title" className="mb-4 scroll-mt-20">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 id="player-projections-title" className="text-base">Player projections <span className="text-[10px] font-normal uppercase tracking-[0.08em] text-[var(--text-secondary)]">· estimates, not results</span></h2>
        {projected ? (
          <Link href={`/forecast?game=${projected.game_id}`} prefetch={false} className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
            Search and sort these →
          </Link>
        ) : null}
      </div>
      {!projected ? (
        <p role="status" data-projections="none" className="card mt-2 border-dashed p-4 text-sm text-[var(--text-secondary)]">
          {published ? 'No player projections are published for this game.' : 'Player projections are not published right now.'}{' '}
          {PROJECTION_TIMING}
        </p>
      ) : (
        <>
          <PredictionTiming issuedAt={projected.timing.issued_at_utc} tipoff={tipoff} />
          {projected.timing.mode === LATE ? (
            <p role="note" className="text-xs text-[var(--accent-warn)]">Issued after tip-off using earlier data only. These are not pre-game predictions.</p>
          ) : null}
          {teams.map((team) => {
            const players = projected.players.filter((p) => p.team === team.abbreviation)
              .sort((a, b) => (b.minutes.value ?? -1) - (a.minutes.value ?? -1) || a.name.localeCompare(b.name))
            const estimated = players.filter((p) => !hasNoEstimate(p))
            const missing = players.filter(hasNoEstimate)
            return (
              <div key={team.abbreviation} className="mt-2" data-projection-team={team.abbreviation}>
                <h3 className="mb-1 text-xs text-[var(--text-primary)]">{team.name}</h3>
                {estimated.length ? (
                  <ProjectionTable caption={`${team.name} player estimates`} showGame={false}
                    rows={estimated.map((player) => ({ player, game: projected }))} />
                ) : <p className="card p-3 text-xs text-[var(--text-secondary)]">No player on this team has an estimate for this game.</p>}
                {missing.length ? (
                  <p className="mt-1 text-[11px] leading-relaxed text-[var(--text-tertiary)]" data-no-estimate>
                    No estimate: {missing.map((p) => p.name).join(', ')}.
                  </p>
                ) : null}
              </div>
            )
          })}
          <div className="mt-2"><ProjectionConditions ranges={hasRanges(projected.players)} /></div>
          <p className="mt-1 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            Experimental estimates: testing was inconclusive, so no accuracy figure or verified probability is claimed.
          </p>
        </>
      )}
    </section>
  )
}
