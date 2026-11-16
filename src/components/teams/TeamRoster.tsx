'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { PhotoCredits } from '@/components/players/PhotoCredits'
import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import type { RosterRow } from '@/lib/courtgeekRosterIndex'
import { rosterPlayerHref } from '@/lib/espnRoster'
import { currentSeason } from '@/lib/standings'
import { nextScheduledGame, type TeamScheduleGame } from '@/lib/teamSchedule'
import { ROSTER_STALE_AFTER_MS } from '@/lib/todaySearch'

/**
 * The published roster. The page is static, so season, age and next opponent are
 * judged in the browser. Until then links carry no opponent, which the profile
 * handles with its own labelled default.
 *
 * **A table, not a grid of cards.** The roster is a record per player with the
 * same three fields each, so it reads as one table with the global `td`/`th`
 * rules: a 1px separator, an 8px cell, tabular numerals on the identifiers.
 * The ESPN id is its own column from 640px up; below that it rides under the
 * name, so a phone shows name and position first and nothing scrolls sideways.
 */
export function TeamRoster({ team, players, snapshot, games }: {
  team: string
  players: RosterRow[]
  snapshot: { season: number; retrievedAt: string } | null
  games: TeamScheduleGame[]
}) {
  const [now, setNow] = useState<number | null>(null)
  useEffect(() => setNow(Date.now()), [])
  const otherSeason = now !== null && !!snapshot && snapshot.season !== currentSeason(new Date(now))
  const stale = now !== null && !!snapshot && !otherSeason && now - Date.parse(snapshot.retrievedAt) > ROSTER_STALE_AFTER_MS
  const next = now === null ? null : nextScheduledGame(games, now)
  const sorted = [...players].sort((a, b) => a.name.localeCompare(b.name))
  const available = snapshot && sorted.length && !otherSeason

  return <section aria-labelledby="team-players" className="mb-8">
    <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
      <h2 id="team-players" className="scroll-mt-20 text-sm">Current roster</h2>
      {available ? <p className="font-numeric text-[11px] text-[var(--text-tertiary)]">{sorted.length} players</p> : null}
    </div>
    {available ? <>
      <div className="card overflow-x-auto" role="region" aria-label={`${team} current roster`} tabIndex={0}>
        <table>
          <thead>
            <tr>
              <th scope="col">Player</th>
              <th scope="col" className="w-16">Pos</th>
              <th scope="col" className="numeric hidden w-28 text-right sm:table-cell">ESPN ID</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map(player => <tr key={player.id} className="h-[52px]">
              <th scope="row" className="font-normal normal-case tracking-normal">
                <Link data-roster-player={player.id} prefetch={false} className="flex items-center gap-3"
                  href={next ? rosterPlayerHref(player.id, next.opponent.abbreviation, next.id) : `/players/espn/${player.id}`}>
                  <PlayerHeadshot identity={{ provider: 'espn', id: player.id }} name={player.name} context="team-roster" />
                  <span className="min-w-0">
                    <span className="block truncate text-sm text-[var(--text-primary)]">{player.name}</span>
                    {/* The id stays reachable on a phone, where its column is dropped. */}
                    <span className="block font-numeric text-[11px] text-[var(--text-tertiary)] sm:hidden">ESPN {player.id}</span>
                  </span>
                </Link>
              </th>
              <td className="font-numeric text-[var(--text-secondary)]">{player.position ?? '—'}</td>
              <td className="numeric hidden text-right text-[var(--text-tertiary)] sm:table-cell">{player.id}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
      <PhotoCredits players={sorted} context="team-roster" />
      <p className="mt-3 max-w-2xl text-xs leading-relaxed text-[var(--text-tertiary)]">
        Source: ESPN team roster, snapshot last changed {new Date(snapshot.retrievedAt).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'America/New_York' })}.{stale ? ' It may be out of date.' : ''} A roster listing does not show who is available, starts or plays.{next ? ` Player links open against ${next.opponent.name}, ${team}’s next published opponent.` : ''}
      </p>
    </> : <p className="card p-4 text-sm text-[var(--text-secondary)]">{otherSeason ? 'The roster snapshot is from another season, so no current roster is shown.' : 'The current roster is unavailable in this publication.'}</p>}
  </section>
}
