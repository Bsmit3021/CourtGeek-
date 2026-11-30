import { StatTile } from '@/components/primitives/StatTile'
import { gameDate, num, signed } from '@/lib/format'
import type { TeamPerformance as Performance } from '@/lib/teamPerformance'

const tile = { dl: true, className: 'card p-3', valueClassName: 'mt-1 text-base sm:text-lg' } as const
const record = (value: { wins: number; losses: number }) => `${value.wins}–${value.losses}`

/** What the team has done this season, from published final scores. */
export function TeamPerformance({ performance, season }: { performance: Performance | null; season: number }) {
  return (
    <section id="team-performance" aria-labelledby="team-performance-title" className="mb-8 scroll-mt-20">
      <h2 id="team-performance-title" className="text-sm">Season performance</h2>
      {performance ? (
        <>
          <p className="mb-3 mt-1 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            Actual results, {season - 1}–{String(season).slice(2)} regular season: {performance.games} {performance.games === 1 ? 'game' : 'games'}
            {performance.through ? ` through ${gameDate(performance.through)}` : ''}, published daily. The current record above can be newer.
          </p>
          <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            <StatTile {...tile} label="Points per game">{num(performance.pointsFor)}</StatTile>
            <StatTile {...tile} label="Points allowed">{num(performance.pointsAgainst)}</StatTile>
            <StatTile {...tile} label="Average margin">{signed(performance.margin)}</StatTile>
            <StatTile {...tile} label="Home record">{record(performance.home)}</StatTile>
            <StatTile {...tile} label="Away record">{record(performance.away)}</StatTile>
          </dl>
        </>
      ) : (
        <p role="status" className="card mt-3 p-4 text-sm text-[var(--text-secondary)]">
          No published results for this team this season. No earlier season is shown in its place.
        </p>
      )}
    </section>
  )
}
