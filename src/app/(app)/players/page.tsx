import Link from 'next/link'

import { AllPlayersToday } from '@/components/today/AllPlayersToday'
import { SlateRollover } from '@/components/today/SlateRollover'
import { TrendingProps } from '@/components/today/TrendingProps'
import { selectAllPlayersToday } from '@/lib/allPlayersToday'
import { dayLabel } from '@/lib/format'
import { loadSlateView, teamNamesOf, type SlateGames } from '@/lib/slateView'
import { selectTrendingProps } from '@/lib/trendingProps'

export const metadata = { title: 'Players' }
export const dynamic = 'force-static'

/**
 * The player directory: every rostered player on the published slate, with
 * the lines books posted and how the last ten games went against them.
 *
 * This is the same `AllPlayersToday` and `TrendingProps` that sat below the
 * Today dashboard, moved here whole — the search, the game and team filters,
 * the market tabs, the "with a line" filter, the availability labels and the
 * pagination are the components that were already audited, not a
 * reimplementation of them.
 *
 * It rolls over at 1:00 AM ET onto the same bundled next day as Today, so
 * the two pages can never show different slates in one session.
 *
 * **No `TodaySearch` here.** This page already is the search: `AllPlayersToday`
 * carries its own "Search players" field alongside the game, team and market
 * filters, all scoped to the slate on screen. The shell-wide typeahead above
 * it was a second box doing a near-identical job two inches away, which only
 * makes a reader choose between them. Today keeps it — there it is the only
 * way to reach a player who is not on tonight's card.
 */
export default function PlayersPage() {
  const { slate, following, roster, history, props } = loadSlateView()

  const view = (day: string, games: SlateGames) => (
    <>
      <header className="mb-5 flex flex-wrap items-end justify-between gap-2">
        <div>
          <p className="eyebrow">{dayLabel(day)}</p>
          <h1 className="mt-1 text-2xl">Every player on the slate</h1>
        </div>
        <Link href={`/games?date=${day}`} prefetch={false}
          className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
          {games.length} {games.length === 1 ? 'game' : 'games'} · scores &amp; matchups →
        </Link>
      </header>
      <div className="mb-6 lg:grid lg:grid-cols-[minmax(0,1fr)_300px] lg:items-start lg:gap-6">
        <AllPlayersToday data={selectAllPlayersToday(games, roster, history, props)} teamNames={teamNamesOf(games)} />
        {/* After the list in source order, so phones read it below. */}
        <div className="mt-6 lg:sticky lg:top-20 lg:mt-0">
          <TrendingProps data={selectTrendingProps(games, roster, history, props, new Date())} />
        </div>
      </div>
    </>
  )

  return (
    <div>
      {slate ? (
        <SlateRollover day={slate[0]}
          next={following && { day: following[0], view: view(following[0], following[1]) }}>
          {view(slate[0], slate[1])}
        </SlateRollover>
      ) : (
        <>
          <header className="mb-5">
            <p className="eyebrow">CourtGeek</p>
            <h1 className="mt-1 text-2xl">Players</h1>
          </header>
          <section className="card mb-6 p-4" aria-labelledby="players-unavailable">
            <h2 id="players-unavailable" className="text-sm">No slate published</h2>
            <p className="mt-2 text-sm text-[var(--text-secondary)]">
              No games are scheduled in this publication, so there is no slate of
              players to list.
            </p>
            <Link href="/games" className="mt-2 inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
              Browse daily slates →
            </Link>
          </section>
        </>
      )}
    </div>
  )
}
