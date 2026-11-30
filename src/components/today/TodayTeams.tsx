'use client'

import Link from 'next/link'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import { StandingsRetry } from '@/components/standings/StandingsRetry'
import { useStandings } from '@/hooks/useStandings'
import { pct } from '@/lib/format'
import { retrievedLabel, standingFor, type Conference, type TeamStanding } from '@/lib/standings'

export interface TodayTeam {
  abbreviation: string
  name: string
  conference: Conference
  logo?: string | null
  /** Model output, null when unpublished. Never observed standings. */
  pPlayoffs: number | null
  pTitle: number | null
}

const CONFERENCES: Array<[Conference, string]> = [['East', 'Eastern Conference'], ['West', 'Western Conference']]

/** Provider rank when verified, then name, so an outage leaves a stable list. */
function ordered(teams: TodayTeam[], standing: (team: TodayTeam) => TeamStanding | null): TodayTeam[] {
  const rank = (team: TodayTeam) => standing(team)?.conferenceRank ?? Number.MAX_SAFE_INTEGER
  return [...teams].sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name))
}

/** The 30 teams on /season: observed record and rank beside the projected chances. */
export function TodayTeams({ teams, children }: { teams: TodayTeam[]; children?: React.ReactNode }) {
  const standings = useStandings({ refreshWhileVisible: true })
  const standing = (team: TodayTeam) => standingFor(standings.snapshot, team.abbreviation)
  const waiting = standings.loading && !standings.failed
  const unavailableRecord = waiting ? 'Loading record' : 'W–L unavailable'

  return <section id="home-teams" aria-labelledby="home-teams-title" className="mb-8 scroll-mt-20">
    <h1 id="home-teams-title" className="mb-1 text-2xl">Teams</h1>
    {children}
    <p role="status" className="mb-3 text-xs leading-relaxed text-[var(--text-secondary)]">
      {standings.snapshot
        ? <>Current-season standings: observed {standings.snapshot.seasonLabel ?? standings.snapshot.season} W–L records and conference ranks from ESPN, last retrieved {retrievedLabel(standings.snapshot.fetchedAt)}. Rechecked about every 5 minutes while this page is open, not instantly.{standings.freshness === 'stale' ? <strong className="font-medium text-[var(--text-primary)]"> Stale: these records may be out of date.</strong> : null}{standings.failed ? ' The latest refresh failed.' : ''}</>
        : waiting ? 'Loading current-season records from ESPN.' : 'Current-season records are unavailable right now. No earlier season is shown in their place.'}
      {' '}Playoff and title chances are projections, not standings.
    </p>
    <StandingsRetry standings={standings} show={standings.failed} />
    <div className="grid gap-4 lg:grid-cols-2">
      {CONFERENCES.map(([conference, title]) => <section key={conference} aria-label={title}>
        <h2 className="eyebrow mb-2">{title}</h2>
        <ul className="grid gap-2">
          {ordered(teams.filter(team => team.conference === conference), standing).map(team => {
            const current = standing(team)
            return <li key={team.abbreviation}>
              <Link href={`/teams/${team.abbreviation}`} prefetch={false} data-team-card={team.abbreviation} className="card flex min-h-[44px] flex-wrap items-center gap-3 p-3">
                <span aria-hidden="true" className="inline-flex shrink-0"><TeamLogo logo={team.logo ?? undefined} abbreviation={team.abbreviation} name={team.name} size={28} /></span>
                <span className="min-w-0 flex-1 basis-[7rem]">
                  <span className="block text-sm leading-snug text-[var(--text-primary)]">{team.name}</span>
                  <span className="mt-0.5 block font-numeric text-xs text-[var(--text-secondary)]">
                    <span className="numeric">{current ? `${current.wins}–${current.losses}` : unavailableRecord}</span>
                    {current ? current.conferenceRank ? ` · #${current.conferenceRank} ${conference}` : ' · Rank unverified' : null}
                  </span>
                </span>
                <span className="ml-auto shrink-0 text-right font-numeric text-[11px] text-[var(--text-secondary)]">
                  <span className="block">Playoffs <span className="numeric text-[var(--text-primary)]">{team.pPlayoffs === null ? 'Unavailable' : pct(team.pPlayoffs, 0)}</span></span>
                  <span className="mt-0.5 block">Title <span className="numeric text-[var(--text-primary)]">{team.pTitle === null ? 'Unavailable' : pct(team.pTitle)}</span></span>
                </span>
              </Link>
            </li>
          })}
        </ul>
      </section>)}
    </div>
  </section>
}
