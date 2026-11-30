'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { SidewaysScroll } from '@/components/primitives/SidewaysScroll'
import { HistoryFreshness } from '@/components/players/HistoryFreshness'
import { PhotoCredits } from '@/components/players/PhotoCredits'
import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { control } from '@/components/predictions/controls'
import type { PlayerHistoryFreshness } from '@/lib/courtgeekPlayerHistory'
import type { RosterRow } from '@/lib/courtgeekRosterIndex'
import { DIRECTORY_WINDOW, sortPlayers, type PlayerForm, type SortKey } from '@/lib/playerDirectory'
import { rosterPlayerHref } from '@/lib/espnRoster'
import { currentSeason } from '@/lib/standings'
import { nextScheduledGame, type TeamScheduleGame } from '@/lib/teamSchedule'
import { ROSTER_STALE_AFTER_MS } from '@/lib/todaySearch'

const SORTS: Array<[SortKey, string]> = [['name', 'Name'], ['pts', 'Points'], ['reb', 'Rebounds'], ['ast', 'Assists'], ['min', 'Minutes']]
const average = (value: number | null | undefined) => (value === null || value === undefined ? '—' : value.toFixed(1))

/**
 * The published roster with each player's averages over recent completed appearances. The
 * page is static, so season, age and next opponent are judged in the browser. Until then
 * links carry no opponent, which the profile handles with its own labelled default.
 *
 * **One fixed table.** It never scrolls sideways: games and minutes join from 640px, and
 * below that they sit under the name. A player without a published figure shows a dash.
 */
export function TeamRoster({ team, players, snapshot, games, forms = {}, freshness = null }: {
  team: string
  players: RosterRow[]
  snapshot: { season: number; retrievedAt: string } | null
  games: TeamScheduleGame[]
  /** Averages by athlete id, from the published player history. */
  forms?: Record<string, PlayerForm>
  freshness?: PlayerHistoryFreshness | null
}) {
  const [now, setNow] = useState<number | null>(null)
  const [sort, setSort] = useState<SortKey>('name')
  useEffect(() => setNow(Date.now()), [])
  const otherSeason = now !== null && !!snapshot && snapshot.season !== currentSeason(new Date(now))
  const stale = now !== null && !!snapshot && !otherSeason && now - Date.parse(snapshot.retrievedAt) > ROSTER_STALE_AFTER_MS
  const next = now === null ? null : nextScheduledGame(games, now)
  const sorted = sortPlayers(players.map(player => ({ ...player, athleteId: player.id })), forms, { key: sort, descending: sort !== 'name' })
  const available = snapshot && sorted.length && !otherSeason
  const hasStats = players.some(player => forms[player.id]?.games)

  return <section aria-labelledby="team-players" className="mb-8">
    <div className="mb-3 flex flex-wrap items-end justify-between gap-2">
      <div>
        <h2 id="team-players" className="scroll-mt-20 text-sm">Current roster</h2>
        {available ? <p className="mt-1 font-numeric text-[11px] text-[var(--text-tertiary)]">{sorted.length} players</p> : null}
      </div>
      {available && hasStats ? <label className="w-40 text-[11px] text-[var(--text-tertiary)]">
        <span className="mb-1 block">Sort players by</span>
        <select value={sort} onChange={event => setSort(event.target.value as SortKey)} className={control}>
          {SORTS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label> : null}
    </div>
    {available ? <>
      {hasStats ? <p className="mb-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        Per-game averages over each player’s last {DIRECTORY_WINDOW} completed appearances this season, or all of them where there are fewer. Games for an earlier team count. GP is the number averaged.
      </p> : <p role="status" className="mb-2 text-xs text-[var(--text-secondary)]">Player statistics are unavailable in this publication.</p>}
      {hasStats && freshness ? <HistoryFreshness freshness={freshness} /> : null}
      <SidewaysScroll label={`${team} roster table`} className="card">
        <table className="min-w-[17rem] table-fixed sm:min-w-[28rem]" aria-label={`${team} current roster`}>
          <thead>
            <tr>
              <th scope="col" className="px-2">Player</th>
              <th scope="col" className="numeric hidden w-14 px-2 text-right sm:table-cell">GP</th>
              <th scope="col" className="numeric hidden w-16 px-2 text-right sm:table-cell">MIN</th>
              <th scope="col" className="numeric w-12 px-1 text-right sm:w-16 sm:px-2">PTS</th>
              <th scope="col" className="numeric w-12 px-1 text-right sm:w-16 sm:px-2">REB</th>
              <th scope="col" className="numeric w-12 px-1 pr-2 text-right sm:w-16 sm:px-2">AST</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map(player => {
              const form = forms[player.id]
              const played = form?.games ?? 0
              return <tr key={player.id} className="h-[52px]">
                <th scope="row" className="px-2 font-normal normal-case tracking-normal">
                  <Link data-roster-player={player.id} prefetch={false} className="flex min-w-0 flex-wrap items-center gap-2"
                    href={next ? rosterPlayerHref(player.id, next.opponent.abbreviation, next.id) : `/players/espn/${player.id}`}>
                    <span className="hidden min-[360px]:flex"><PlayerHeadshot identity={{ provider: 'espn', id: player.id }} name={player.name} context="team-roster" /></span>
                    <span className="min-w-0 flex-1 basis-[5rem]">
                      <span className="block break-words text-sm leading-snug text-[var(--text-primary)]">{player.name}</span>
                      <span className="block font-numeric text-[11px] text-[var(--text-tertiary)]">
                        {player.position ?? 'Position —'}
                        <span className="sm:hidden">{hasStats ? ` · ${played} GP · ${average(form?.min.average)} MIN` : ''}</span>
                      </span>
                    </span>
                  </Link>
                </th>
                <td className="numeric hidden px-2 text-right text-[var(--text-secondary)] sm:table-cell">{played || '—'}</td>
                <td className="numeric hidden px-2 text-right text-[var(--text-secondary)] sm:table-cell">{average(form?.min.average)}</td>
                <td className="numeric px-1 text-right text-[var(--text-primary)] sm:px-2">{average(form?.pts.average)}</td>
                <td className="numeric px-1 text-right sm:px-2">{average(form?.reb.average)}</td>
                <td className="numeric px-1 pr-2 text-right sm:px-2">{average(form?.ast.average)}</td>
              </tr>
            })}
          </tbody>
        </table>
      </SidewaysScroll>
      <PhotoCredits players={sorted} context="team-roster" />
      <p className="mt-3 max-w-2xl text-xs leading-relaxed text-[var(--text-tertiary)]">
        Source: ESPN team roster, snapshot last changed {new Date(snapshot.retrievedAt).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'America/New_York' })}.{stale ? ' It may be out of date.' : ''} A roster listing does not show who is available, starts or plays.{next ? ` Player links open against ${next.opponent.name}, ${team}’s next published opponent.` : ''}
      </p>
    </> : <p className="card p-4 text-sm text-[var(--text-secondary)]">{otherSeason ? 'The roster snapshot is from another season, so no current roster is shown.' : 'The current roster is unavailable in this publication.'}</p>}
  </section>
}
