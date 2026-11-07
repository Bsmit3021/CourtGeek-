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
      <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
        {sorted.map(player => <li key={player.id}>
          <Link data-roster-player={player.id} prefetch={false} className="card flex min-h-[44px] items-center justify-between gap-3 p-3"
            href={next ? rosterPlayerHref(player.id, next.opponent.abbreviation, next.id) : `/players/espn/${player.id}`}>
            <span className="flex min-w-0 items-center gap-3">
              <PlayerHeadshot identity={{ provider: 'espn', id: player.id }} name={player.name} context="team-roster" />
              <span className="min-w-0 truncate text-sm text-[var(--text-primary)]">{player.name}</span>
            </span>
            <span className="shrink-0 text-right font-numeric text-[11px] text-[var(--text-tertiary)]">{player.position ? `${player.position} · ` : ''}ESPN {player.id}</span>
          </Link>
        </li>)}
      </ul>
      <PhotoCredits players={sorted} context="team-roster" />
      <p className="mt-3 max-w-2xl text-xs leading-relaxed text-[var(--text-tertiary)]">
        Source: ESPN team roster, snapshot last changed {new Date(snapshot.retrievedAt).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'America/New_York' })}.{stale ? ' It may be out of date.' : ''} A roster listing does not show who is available, starts or plays.{next ? ` Player links open against ${next.opponent.name}, ${team}’s next published opponent.` : ''}
      </p>
    </> : <p className="card p-4 text-sm text-[var(--text-secondary)]">{otherSeason ? 'The roster snapshot is from another season, so no current roster is shown.' : 'The current roster is unavailable in this publication.'}</p>}
  </section>
}
