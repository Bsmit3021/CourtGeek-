'use client'

import { StatTile } from '@/components/primitives/StatTile'
import { StandingsRetry } from '@/components/standings/StandingsRetry'
import { useStandings } from '@/hooks/useStandings'
import { pct } from '@/lib/format'
import { retrievedLabel, standingFor } from '@/lib/standings'

const tile = { dl: true, className: 'card p-3', valueClassName: 'mt-1 text-base sm:text-lg' } as const

/** ESPN's own signed run, in words: never a zero when none is published. */
const streak = (value: number | null | undefined) =>
  value ? `${value > 0 ? 'Won' : 'Lost'} ${Math.abs(value)}` : '—'

/** Observed record only. Unavailable stays unavailable: never a projection, last season or zero. */
export function TeamRecord({ abbreviation }: { abbreviation: string }) {
  const standings = useStandings({ refreshWhileVisible: true })
  const team = standingFor(standings.snapshot, abbreviation)
  const waiting = standings.loading && !standings.failed
  const empty = waiting ? 'Loading' : 'Unavailable'
  return <section id="team-record" aria-label="Current-season record" className="mb-4 scroll-mt-20">
    <h2 className="mb-3 text-sm">Current record</h2>
    <dl className="tiles [--cols:5]">
      <StatTile {...tile} label="Record">{team ? `${team.wins}–${team.losses}` : empty}</StatTile>
      <StatTile {...tile} label="Conference rank">{team ? team.conferenceRank ? `#${team.conferenceRank} ${team.conference}` : 'Unverified' : empty}</StatTile>
      <StatTile {...tile} label="Last 10">{team ? team.lastTen ? `${team.lastTen.wins}–${team.lastTen.losses}` : '—' : empty}</StatTile>
      <StatTile {...tile} label="Streak">{team ? streak(team.streak) : empty}</StatTile>
      <StatTile {...tile} label="Win percentage" className="card hidden p-3 sm:block">{team?.winPct != null ? pct(team.winPct) : team ? '—' : empty}</StatTile>
    </dl>
    <p role="status" className="mt-2 text-xs leading-relaxed text-[var(--text-secondary)]">
      {standings.snapshot
        ? <>{standings.snapshot.seasonLabel ?? standings.snapshot.season} season, observed standings from ESPN, last retrieved {retrievedLabel(standings.snapshot.fetchedAt)}. Rechecked about every 5 minutes while this page is open, not instantly.{standings.freshness === 'stale' ? <strong className="font-medium text-[var(--text-primary)]"> Stale: this record may be out of date.</strong> : null}{standings.failed ? ' The latest refresh failed.' : ''}</>
        : waiting ? 'Loading current-season standings from ESPN.' : 'Current-season standings are unavailable right now. No earlier season is shown in their place.'}
    </p>
    <StandingsRetry standings={standings} show={standings.failed} />
  </section>
}
