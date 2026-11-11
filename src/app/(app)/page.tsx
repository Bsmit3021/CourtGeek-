import Link from 'next/link'

import { AllPlayersToday } from '@/components/today/AllPlayersToday'
import { SlateRollover } from '@/components/today/SlateRollover'
import { TodaySearch } from '@/components/today/TodaySearch'
import { TrendingProps } from '@/components/today/TrendingProps'
import { selectAllPlayersToday } from '@/lib/allPlayersToday'
import { getGameForecasts, groupByDay } from '@/lib/artifacts'
import { getPlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'
import { readPlayerPropsArtifact } from '@/lib/courtgeekPlayerProps'
import { getRosterIndex, mergeSearchPlayers } from '@/lib/courtgeekRosterIndex'
import { dayLabel } from '@/lib/format'
import { selectSlateIndex } from '@/lib/slate'
import { selectTrendingProps } from '@/lib/trendingProps'
import type { SearchPlayer } from '@/lib/todaySearch'

export const metadata = { title: 'Today' }
export const dynamic = 'force-static'

/**
 * Today is the player-props view of the displayed slate. Game cards live on
 * /games; season projections and award watchlists live on /projections.
 */
export default function HomePage() {
  const forecasts = getGameForecasts()
  const days = forecasts ? groupByDay(forecasts.games) : []
  // The Eastern-date slate (lib/slate.ts); earlier days still in the file are skipped.
  const slateIndex = selectSlateIndex(days, new Date())
  const slate = slateIndex === -1 ? undefined : days[slateIndex]

  const historyArtifact = getPlayerHistoryArtifact()
  const roster = getRosterIndex()
  const propsArtifact = readPlayerPropsArtifact()
  const historyPlayers: SearchPlayer[] = Object.values(historyArtifact?.players ?? {}).map((player) => ({
    id: player.identity.athlete_id,
    name: player.identity.display_name,
    shortName: player.identity.short_name,
    lastTeam: player.observations.at(-1)?.team_abbreviation ?? null,
  }))
  const searchPlayers = mergeSearchPlayers(historyPlayers, roster)
  const search = <TodaySearch players={searchPlayers} roster={roster && { season: roster.season, retrievedAt: roster.retrievedAt }} />

  // One complete view per slate day. The next published day is bundled too,
  // so a page built before 1:00 AM ET switches to it in the browser at 1:00
  // exactly, from the schedule and rosters already in this build. Its lines
  // are only ever lines for its own game ids (none, until props publish).
  const view = (day: string, games: typeof days[number][1]) => {
    const trending = selectTrendingProps(games, roster, historyArtifact, propsArtifact, new Date())
    const allPlayers = selectAllPlayersToday(games, roster, historyArtifact, propsArtifact)
    const teamNames = Object.fromEntries(games.flatMap((g) => [[g.home.abbreviation, g.home.name], [g.away.abbreviation, g.away.name]]))
    return <>
      <header className="mb-5 flex flex-wrap items-end justify-between gap-2">
        <div>
          <p className="eyebrow">{dayLabel(day)}</p>
          <h1 className="mt-1 text-2xl">Today&apos;s player props</h1>
        </div>
        <Link href={`/games?date=${day}`} prefetch={false} className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
          {games.length} {games.length === 1 ? 'game' : 'games'} · scores &amp; matchups →
        </Link>
      </header>
      {search}
      <div className="mb-6 lg:grid lg:grid-cols-[minmax(0,1fr)_300px] lg:items-start lg:gap-6">
        <AllPlayersToday data={allPlayers} teamNames={teamNames} />
        {/* After the list in source order, so phones read it below. */}
        <div className="mt-6 lg:sticky lg:top-20 lg:mt-0"><TrendingProps data={trending} /></div>
      </div>
    </>
  }
  const following = slateIndex === -1 ? undefined : days[slateIndex + 1]

  return (
    <div>
      {slate ? (
        // Past the last bundled day, the gate withdraws the build's players
        // and lines and shows the reader's real NBA date instead.
        <SlateRollover day={slate[0]} search={search}
          next={following && { day: following[0], view: view(following[0], following[1]) }}>
          {view(slate[0], slate[1])}
        </SlateRollover>
      ) : <>
        <header className="mb-5 flex flex-wrap items-end justify-between gap-2">
          <div>
            <p className="eyebrow">CourtGeek</p>
            <h1 className="mt-1 text-2xl">Today&apos;s player props</h1>
          </div>
        </header>
        {search}
        <section className="card mb-6 p-4" aria-labelledby="home-unavailable">
          <h2 id="home-unavailable" className="text-sm">No slate published</h2>
          <p className="mt-2 text-sm text-[var(--text-secondary)]">No games are scheduled in this publication, so no player lines are shown.</p>
          <Link href="/games" className="mt-2 inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">Browse daily slates →</Link>
        </section>
      </>}
    </div>
  )
}
