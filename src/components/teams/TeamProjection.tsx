import Link from 'next/link'

import { ProjectionStamp } from '@/components/projections/ProjectionStamp'
import { StatTile } from '@/components/primitives/StatTile'
import type { SeasonProjections } from '@/lib/artifacts'
import { num, pct } from '@/lib/format'

const tile = { dl: true, className: 'card border-dashed p-3', valueClassName: 'mt-1 text-base sm:text-lg' } as const

/** The published simulation's figures for one team. Estimates, kept apart from results. */
export function TeamProjection({ projections, teamId }: { projections: SeasonProjections | null; teamId: number }) {
  const team = projections?.teams.find((entry) => entry.team_id === teamId)
  return (
    <section id="team-projection" aria-labelledby="team-projection-title" className="mb-8 scroll-mt-20">
      <h2 id="team-projection-title" className="text-sm">Season projection</h2>
      {projections && team ? (
        <>
          <p className="mb-1 mt-1 text-[11px] leading-relaxed text-[var(--text-secondary)]">Estimates, not results.</p>
          <ProjectionStamp season={projections.season} simulations={projections.simulations} gamesPlayed={projections.games_played}
            gamesRemaining={projections.games_remaining} generatedAt={projections.generated_at}>
            <p>
              Likely wins is the middle 80% of simulated seasons. Playoff chance includes reaching the playoffs through the
              play-in; play-in chance is finishing 7th–10th.
            </p>
          </ProjectionStamp>
          <dl className="tiles mt-3 [--cols:6]">
            <StatTile {...tile} label="Projected W–L">{team.wins.toFixed(1)}–{team.losses.toFixed(1)}</StatTile>
            <StatTile {...tile} label="Likely wins">{num(team.wins_p10, 0)}–{num(team.wins_p90, 0)}</StatTile>
            <StatTile {...tile} label="Playoff chance">{pct(team.p_playoffs, 0)}</StatTile>
            <StatTile {...tile} label="Play-in chance">{pct(team.p_play_in, 0)}</StatTile>
            <StatTile {...tile} label="Conference title">{pct(team.p_conference_title)}</StatTile>
            <StatTile {...tile} label="NBA title">{pct(team.p_championship)}</StatTile>
          </dl>
          <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">Injuries and roster changes are not inputs.</p>
          <Link href="/season#projected-standings" prefetch={false} className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
            Projected standings →
          </Link>
        </>
      ) : (
        <p role="status" className="card mt-3 p-4 text-sm text-[var(--text-secondary)]">No season projection is published for this team.</p>
      )}
    </section>
  )
}
