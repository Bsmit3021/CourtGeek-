import Link from 'next/link'

import { AllPlayersToday } from '@/components/today/AllPlayersToday'
import { SlateRollover } from '@/components/today/SlateRollover'
import { selectAllPlayersToday } from '@/lib/allPlayersToday'
import { dayLabel } from '@/lib/format'
import { MATCHUP_OPPONENTS } from '@/lib/matchupOpponents'
import { directoryBeyondSlate, playerCatalog } from '@/lib/playerCatalog'
import { directoryForms } from '@/lib/playerDirectory'
import { PROPS } from '@/lib/propObservation'
import { loadSlateView, teamNamesOf, type SlateGames } from '@/lib/slateView'

export const metadata = { title: 'Players' }
export const dynamic = 'force-static'

/**
 * The player directory: the published player catalog (current rosters plus
 * athletes known from game history), or just the players on the displayed
 * slate, as a compact table of per-game averages over up to twenty
 * appearances. Search, filters, sorting and slate lines and statuses live in
 * `AllPlayersToday`.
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
  const catalog = playerCatalog(history, roster, new Date())
  const allTeamNames = Object.fromEntries(MATCHUP_OPPONENTS.map((team) => [team.abbreviation, team.name]))

  const directory = (games: SlateGames) => {
    const data = selectAllPlayersToday(games, roster, history, props)
    const { offSlate, roleRank } = directoryBeyondSlate(catalog, data.players, history)
    // The table reads averages from `forms`; the per-game series stay behind.
    const players = data.players.map((p) => ({ ...p, dates: [], markets: Object.fromEntries(
      PROPS.map(({ key }) => [key, { ...p.markets[key], values: [], l5: null, l10: null }])) as unknown as typeof p.markets }))
    return (
      <div className="mb-6">
        <AllPlayersToday data={{ ...data, players }} teamNames={teamNamesOf(games)} allTeamNames={allTeamNames}
          offSlate={offSlate} roleRank={roleRank}
          forms={directoryForms([...data.players, ...offSlate], history)} windowMax={history?.window_max} />
      </div>
    )
  }

  const view = (day: string, games: SlateGames) => (
    <>
      <header className="mb-4 flex flex-wrap items-end justify-between gap-2">
        <div>
          <p className="eyebrow">{dayLabel(day)}</p>
          <h1 className="mt-1 text-2xl">Players</h1>
        </div>
        <Link href={`/games?date=${day}`} prefetch={false}
          className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
          {games.length} {games.length === 1 ? 'game' : 'games'} · scores &amp; matchups →
        </Link>
      </header>
      {directory(games)}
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
          <header className="mb-4">
            <p className="eyebrow">CourtGeek</p>
            <h1 className="mt-1 text-2xl">Players</h1>
          </header>
          <section className="card mb-4 p-4" aria-labelledby="players-unavailable">
            <h2 id="players-unavailable" className="text-sm">No slate published</h2>
            <p className="mt-2 text-sm text-[var(--text-secondary)]">
              No games are scheduled in this publication, so there are no slate games, lines or injury statuses.
            </p>
            <Link prefetch={false} href="/games" className="mt-2 inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
              Browse daily slates →
            </Link>
          </section>
          {catalog.length ? directory([]) : null}
        </>
      )}
    </div>
  )
}
