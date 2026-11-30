'use client'

import Link from 'next/link'
import { useState } from 'react'

import { SidewaysScroll } from '@/components/primitives/SidewaysScroll'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import { StandingsRetry } from '@/components/standings/StandingsRetry'
import { useStandings } from '@/hooks/useStandings'
import { retrievedLabel, type Conference } from '@/lib/standings'
import { cn } from '@/lib/utils'

const CONFERENCES: Conference[] = ['East', 'West']
const cell = 'numeric px-1 text-right'

/** ESPN's own three decimals without the leading zero — .732, as every table prints it. */
const winPercentage = (value: number | null): string =>
  value === null ? '—' : value.toFixed(3).replace(/^0/, '')

/** The leader is level with itself, and ESPN prints that as a dash, not 0.0. */
const behind = (value: number | null): string =>
  value === null ? '—' : value === 0 ? '—' : value % 1 === 0 ? String(value) : value.toFixed(1)

/**
 * One conference at a time, beside the games: observed ESPN records in ESPN's
 * seed order, which carries the league's own tiebreaks and is never re-derived
 * from win percentage. A missing value is a dash, never a zero. Nothing here is
 * modelled.
 */
export function StandingsPanel() {
  const [conference, setConference] = useState<Conference>('East')
  const standings = useStandings({ refreshWhileVisible: true })
  const all = standings.snapshot?.teams ?? []
  const teams = all.filter(team => team.conference === conference)
  // A conference is shown whole or not at all.
  const complete = CONFERENCES.every(side => all.some(team => team.conference === side))

  return (
    <section aria-labelledby="standings-panel-title" data-standings-panel className="card min-w-0 p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 id="standings-panel-title" className="text-sm">Standings</h2>
        <div role="group" aria-label="Conference" className="flex gap-1">
          {CONFERENCES.map(side => (
            <button key={side} type="button" aria-pressed={conference === side} onClick={() => setConference(side)}
              className={cn('min-h-[44px] min-w-[56px] rounded-md border px-3 text-xs',
                conference === side ? 'is-selected' : 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]')}>
              {side}
            </button>
          ))}
        </div>
      </div>

      {!complete ? (
        <div className="py-3">
          <p role="status" className="text-xs text-[var(--text-secondary)]">
            {standings.loading && !standings.failed ? 'Loading current-season standings from ESPN.' : 'Standings are unavailable. They return when the next refresh succeeds.'}
          </p>
          <StandingsRetry standings={standings} show={standings.failed || !standings.loading} />
        </div>
      ) : (
        <>
          <SidewaysScroll label="Standings table">
          <table>
            <caption className="sr-only">{conference}ern Conference standings in the provider’s seed order</caption>
            <thead>
              <tr>
                <th scope="col" className={`${cell} w-6`}>#</th>
                <th scope="col" className="px-1">Team</th>
                <th scope="col" className={cell}>W</th>
                <th scope="col" className={cell}>L</th>
                <th scope="col" className={cell}>PCT</th>
                <th scope="col" className={cell}>GB</th>
              </tr>
            </thead>
            <tbody>
              {teams.map((team, index) => (
                // Cut lines: seeds 1–6 are in, 7–10 play in.
                <tr key={team.espnTeamId} className={index === 5 || index === 9 ? 'border-b-2 border-b-[var(--border-hover)]' : undefined}>
                  <td className={`${cell} text-[var(--text-tertiary)]`}>{team.conferenceRank ?? '—'}</td>
                  <td className="px-1">
                    <Link href={`/teams/${team.abbreviation}`} prefetch={false}
                      className="flex min-h-[28px] items-center gap-2 text-[var(--text-primary)] hover:text-[var(--accent-brand)]">
                      {/* The mark carries the full team name for assistive tech. */}
                      <TeamLogo logo={team.logo} abbreviation={team.abbreviation} name={team.name} size={18} />
                      <span aria-hidden="true" className="font-numeric text-xs">{team.abbreviation}</span>
                    </Link>
                  </td>
                  <td className={cell}>{team.wins}</td>
                  <td className={cell}>{team.losses}</td>
                  <td className={cell}>{winPercentage(team.winPct)}</td>
                  <td className={cell}>{behind(team.gamesBehind)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          </SidewaysScroll>
          <p role="status" className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            ESPN records, retrieved {retrievedLabel(standings.snapshot!.fetchedAt)}.
            {teams.some(team => team.conferenceRank === null) ? ' Seeds unverified; rows are in ESPN’s listed order.' : ''}
            {standings.freshness === 'stale' ? <strong className="font-medium text-[var(--text-primary)]"> Stale: may be out of date.</strong> : null}
            {standings.failed ? ' The latest refresh failed.' : ''}
          </p>
          <StandingsRetry standings={standings} show={standings.failed} />
        </>
      )}
    </section>
  )
}
