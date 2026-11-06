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
  const permitted = permittedAthleteImage({ provider: 'espn', id: contender.athleteId })
  const initials = contender.name.split(/\s+/).map(part => Array.from(part)[0]).slice(0, 2).join('')
  return <div className="flex aspect-[4/3] items-center justify-center overflow-hidden rounded-sm bg-[var(--muted-bg)]">
    {permitted && !failed
      // eslint-disable-next-line @next/next/no-img-element
      ? <img src={permitted.src} alt={`${contender.name} portrait`} loading="lazy" onError={() => setFailed(true)} className="h-full w-full object-cover object-top" />
      : <span aria-hidden="true" className="font-numeric text-2xl font-semibold text-[var(--text-secondary)]">{initials}</span>}
  </div>
}

const seasonLabel = (season: number) => `${season - 1}–${String(season).slice(2)}`

export function MvpWatchlist({ watchlist }: { watchlist: Watchlist | null }) {
  const [now, setNow] = useState<number | null>(null)
  useEffect(() => setNow(Date.now()), [])
  const otherSeason = now !== null && !!watchlist && watchlist.season !== currentSeason(new Date(now))
  const ok = watchlist?.status === 'ok' && !otherSeason
  const stale = ok && now !== null && !!watchlist.asOf && now - Date.parse(watchlist.asOf) > MVP_STALE_AFTER_MS

  return <section id="home-mvp" aria-labelledby="home-mvp-title" className="mb-8 scroll-mt-20">
    <h2 id="home-mvp-title" className="text-sm">Top 5 MVP Contenders</h2>
    <p className="mb-3 mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">CourtGeek&apos;s current-season MVP watchlist, based on observed player performance and team results.</p>
    {ok ? <>
      <ol className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
        {watchlist.contenders.map(c => <li key={c.athleteId} className="min-w-0">
          <Link href={`/players/espn/${c.athleteId}`} prefetch={false} data-mvp-card={c.athleteId} className="card flex h-full flex-col gap-2 p-3 transition-colors hover:border-[var(--accent-brand)]">
            <Portrait contender={c} />
            <p className="font-numeric text-[11px] text-[var(--accent-brand)]">#{c.rank} on watchlist</p>
            <div className="min-w-0">
              <p className="text-sm font-semibold text-[var(--text-primary)]">{c.name}</p>
              <p className="mt-0.5 text-xs text-[var(--text-secondary)]">{c.teamName} · {c.teamWins}–{c.teamLosses}</p>
            </div>
            <dl className="mt-auto grid grid-cols-3 gap-1 border-t border-[var(--border-color)] pt-2 text-center">
              {([['PTS', c.pts], ['REB', c.reb], ['AST', c.ast]] as const).map(([label, value]) => <div key={label}>
                <dt className="font-numeric text-[10px] text-[var(--text-tertiary)]">{label}</dt>
                <dd className="numeric text-sm text-[var(--text-primary)]">{value.toFixed(1)}</dd>
              </div>)}
            </dl>
            <p className="font-numeric text-[11px] text-[var(--text-tertiary)]">{c.gamesPlayed} games played</p>
          </Link>
        </li>)}
      </ol>
      <p className="mt-3 text-xs leading-relaxed text-[var(--text-secondary)]">
        {seasonLabel(watchlist.season)} regular season. Per-game averages and team records through games of {new Date(watchlist.asOf!).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'America/New_York' })}, so a record may trail the live standings below. Source: ESPN box scores and team rosters. Not an official NBA MVP vote.{stale ? <strong className="font-medium text-[var(--text-primary)]"> Stale: this list may be out of date.</strong> : null}
      </p>
      <details className="mt-1 text-xs text-[var(--text-secondary)]">
        <summary className="min-h-[44px] cursor-pointer py-3 font-numeric">How the watchlist works</summary>
        <p className="max-w-2xl pb-2 leading-relaxed">Each player is scored by points, rebounds and assists per game, added together, then multiplied by 0.75 plus half their team&apos;s win percentage, so a .500 team is neutral. To qualify, a player must be on a current roster and have played at least {watchlist.minGames} games and {Math.round(watchlist.minTeamShare * 100)}% of their team&apos;s completed games. Only completed regular-season games actually played count. It is a CourtGeek statistical list: it ignores defense and voter narrative, and it is not a prediction.</p>
      </details>
    </> : <p role="status" className="card p-4 text-sm text-[var(--text-secondary)]">
      {watchlist?.status === 'insufficient_data' && !otherSeason ? 'Not enough games have been played this season to name five contenders.' : 'The current-season MVP watchlist is unavailable right now. No earlier season is shown in its place.'}
    </p>}
  </section>
}
