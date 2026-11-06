'use client'

import { StatTile } from '@/components/primitives/StatTile'
import { useStandings } from '@/hooks/useStandings'
import { pct } from '@/lib/format'
import { retrievedLabel, standingFor } from '@/lib/standings'

/** Observed record only. Unavailable stays unavailable: never a projection, last season or zero. */
export function TeamRecord({ abbreviation }: { abbreviation: string }) {
  const standings = useStandings({ refreshWhileVisible: true })
  const team = standingFor(standings.snapshot, abbreviation)
  const empty = standings.loading ? 'Loading' : 'Unavailable'
  return <section id="team-record" aria-label="Current-season record" className="mb-4 scroll-mt-20">
    <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3">
      <StatTile dl label="Record" className="card p-3" valueClassName="mt-1 text-lg">{team ? `${team.wins}–${team.losses}` : empty}</StatTile>
      <StatTile dl label="Conference rank" className="card p-3" valueClassName="mt-1 text-lg">{team ? team.conferenceRank ? `#${team.conferenceRank} ${team.conference}` : 'Unverified' : empty}</StatTile>
      <StatTile dl label="Win percentage" className="card hidden p-3 sm:block" valueClassName="mt-1 text-lg">{team?.winPct != null ? pct(team.winPct) : team ? '—' : empty}</StatTile>
    </dl>
    <p role="status" className="mt-2 text-xs leading-relaxed text-[var(--text-secondary)]">
      {standings.snapshot
        ? <>{standings.snapshot.seasonLabel ?? standings.snapshot.season} season, observed standings from ESPN, last retrieved {retrievedLabel(standings.snapshot.fetchedAt)}. Rechecked about every 5 minutes while this page is open, not instantly.{standings.freshness === 'stale' ? <strong className="font-medium text-[var(--text-primary)]"> Stale: this record may be out of date.</strong> : null}</>
        : standings.loading ? 'Loading current-season standings from ESPN.' : 'Current-season standings are unavailable right now. No earlier season is shown in their place.'}
    </p>
  </section>
}
