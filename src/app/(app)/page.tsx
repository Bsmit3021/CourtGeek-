import Link from 'next/link'

import { TodayDashboard } from '@/components/today/TodayDashboard'
import { SlateRollover } from '@/components/today/SlateRollover'
import { TodaySearch } from '@/components/today/TodaySearch'
import { selectAllPlayersToday } from '@/lib/allPlayersToday'
import { loadSlateView, teamLogosOf, teamNamesOf, type SlateGames } from '@/lib/slateView'

export const metadata = { title: 'Today' }
export const dynamic = 'force-static'

/**
 * Today is the dashboard: the slate at a glance. The hero, the players on
 * tonight's games, one player's recent form and the upcoming fixtures.
 *
 * **The full directory lives on /players.** It used to sit under this page,
 * which meant Today answered two different questions — "what is on tonight"
 * and "find me one player among four hundred" — and answered the second one
 * below the fold. The search, the game and team filters and the availability
 * labels all moved intact; nothing was dropped on the way.
 */
export default function HomePage() {
  const { slate, following, roster, history, props, searchPlayers } = loadSlateView()
  const search = <TodaySearch players={searchPlayers} roster={roster && { season: roster.season, retrievedAt: roster.retrievedAt }} />

  // One complete view per slate day. The next published day is bundled too,
  // so a page built before 1:00 AM ET switches to it in the browser at 1:00
  // exactly, from the schedule and rosters already in this build. Its lines
  // are only ever lines for its own game ids (none, until props publish).
  const view = (day: string, games: SlateGames) => (
    <TodayDashboard
      data={selectAllPlayersToday(games, roster, history, props)}
      teamNames={teamNamesOf(games)}
      teamLogos={teamLogosOf(games)}
      day={day}
      search={search}
    />
  )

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
