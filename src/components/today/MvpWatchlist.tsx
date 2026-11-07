'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'
import { permittedAthleteImage } from '@/lib/athleteIdentity'
import type { MvpContender, MvpWatchlist as Watchlist } from '@/lib/courtgeekMvpWatchlist'
import { currentSeason } from '@/lib/standings'

/** Past this with no new game, the list is labelled as possibly out of date. */
export const MVP_STALE_AFTER_MS = 4 * 24 * 3_600_000

/**
 * A portrait-sized area. Shows an image only if the site's permission check
 * returns one for this athlete; today none is verified, so it shows initials.
 */
function Portrait({ contender }: { contender: MvpContender }) {
  const [failed, setFailed] = useState(false)
  const permitted = permittedAthleteImage({ provider: 'espn', id: contender.athleteId }, 'mvp-watchlist')
  const initials = contender.name.split(/\s+/).map(part => Array.from(part)[0]).slice(0, 2).join('')
  return <div className="flex aspect-[4/3] items-center justify-center overflow-hidden rounded-sm bg-[var(--muted-bg)]">
    {permitted && !failed
      // eslint-disable-next-line @next/next/no-img-element
      ? <img src={permitted.src} alt={`${contender.name} portrait`} loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover object-top" />
      : <span aria-hidden="true" className="font-numeric text-2xl font-semibold text-[var(--text-secondary)]">{initials}</span>}
  </div>
}

const longDate = (value: string, timeZone: string) => new Date(value).toLocaleDateString('en-US', { month: 'long', day: 'numeric', year: 'numeric', timeZone })
const seasonLabel = (season: number) => `${season - 1}–${String(season).slice(2)}`

export function MvpWatchlist({ watchlist }: { watchlist: Watchlist | null }) {
  const [now, setNow] = useState<number | null>(null)
  useEffect(() => setNow(Date.now()), [])
  const otherSeason = now !== null && !!watchlist && watchlist.season !== currentSeason(new Date(now))
  const ok = !!watchlist && !otherSeason
  const stale = ok && now !== null && !!watchlist.asOf && now - Date.parse(watchlist.asOf) > MVP_STALE_AFTER_MS

  return <section id="home-mvp" aria-labelledby="home-mvp-title" className="mb-8 scroll-mt-20">
    <h2 id="home-mvp-title" className="text-sm">Top 5 MVP Contenders</h2>
    <p className="mb-3 mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
      {watchlist && ok ? <>These five candidates and their order come from ESPN&apos;s {longDate(watchlist.rankingSource.publishedOn, 'UTC')} expert forecast. Their statistics are from actual {seasonLabel(watchlist.season)} games.</> : 'ESPN expert forecast candidates with their current-season statistics.'}
    </p>
    {ok ? <>
      <ol className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
        {watchlist.contenders.map(c => <li key={c.athleteId} className="min-w-0">
          <Link href={`/players/espn/${c.athleteId}`} prefetch={false} data-mvp-card={c.athleteId} className="card flex h-full flex-col gap-2 p-3 transition-colors hover:border-[var(--accent-brand)]">
            <Portrait contender={c} />
            <p className="font-numeric text-[11px] text-[var(--accent-brand)]">#{c.rank} in ESPN forecast</p>
            <div className="min-w-0">
              <p className="text-sm font-semibold text-[var(--text-primary)]">{c.name}</p>
              <p className="mt-0.5 text-xs text-[var(--text-secondary)]">{c.teamName ? <>{c.teamName}{c.teamWins !== null && c.teamLosses !== null ? ` · ${c.teamWins}–${c.teamLosses}` : ''}</> : 'Current team unavailable'}</p>
              <p className="mt-0.5 font-numeric text-[11px] text-[var(--text-tertiary)]">{c.expertPoints} {watchlist.rankingSource.pointsLabel}</p>
            </div>
            {c.gamesPlayed > 0 ? <>
              <dl className="mt-auto grid grid-cols-3 gap-1 border-t border-[var(--border-color)] pt-2 text-center">
                {([['PTS', c.pts], ['REB', c.reb], ['AST', c.ast]] as const).map(([label, value]) => <div key={label}>
                  <dt className="font-numeric text-[10px] text-[var(--text-tertiary)]">{label}</dt>
                  <dd className="numeric text-sm text-[var(--text-primary)]">{value!.toFixed(1)}</dd>
                </div>)}
              </dl>
              <p className="font-numeric text-[11px] text-[var(--text-tertiary)]">{c.gamesPlayed} {c.gamesPlayed === 1 ? 'game' : 'games'} played</p>
            </> : <p className="mt-auto border-t border-[var(--border-color)] pt-2 text-xs text-[var(--text-secondary)]">Statistics unavailable: no qualifying {seasonLabel(watchlist.season)} games recorded.</p>}
          </Link>
        </li>)}
      </ol>
      <p className="mt-3 text-xs leading-relaxed text-[var(--text-secondary)]">
        {seasonLabel(watchlist.season)} regular season. {watchlist.asOf ? <>Per-game averages and team records as of games through {longDate(watchlist.asOf, 'America/New_York')}, so a record may trail the live standings below.</> : 'No completed games are recorded yet.'} Ranking source: <a href={watchlist.rankingSource.url} target="_blank" rel="noopener noreferrer" className="underline">{watchlist.rankingSource.publisher} expert forecast</a>, published {longDate(watchlist.rankingSource.publishedOn, 'UTC')}. A dated preseason forecast, not official MVP voting or a real-time NBA ranking.{stale ? <strong className="font-medium text-[var(--text-primary)]"> Stale: these statistics may be out of date.</strong> : null}
      </p>
      <details className="mt-1 text-xs text-[var(--text-secondary)]">
        <summary className="min-h-[44px] cursor-pointer py-3">How the watchlist works</summary>
        <p className="max-w-2xl pb-2 leading-relaxed">ESPN&apos;s expert panel chose these five players and their order before the season, and the {watchlist.rankingSource.pointsLabel} shown are its voting totals. Current play does not move a player up, down or off this list. CourtGeek separately updates the statistics from completed regular-season box scores for games actually played, and the team and record from the current roster and those same results. If a candidate has no qualifying games, the card says so rather than showing another player.</p>
      </details>
    </> : <p role="status" className="card p-4 text-sm text-[var(--text-secondary)]">
      The current-season MVP watchlist is unavailable right now. No earlier season is shown in its place.
    </p>}
  </section>
}
