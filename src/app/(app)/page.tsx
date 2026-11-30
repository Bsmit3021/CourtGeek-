import Link from 'next/link'

import { DailySlate } from '@/components/schedule/DailySlate'
import { StandingsPanel } from '@/components/standings/StandingsPanel'
import { TodayPlayers } from '@/components/today/TodayPlayers'
import { TrendingPlayers } from '@/components/today/TrendingPlayers'
import { TodaySearch } from '@/components/today/TodaySearch'
import { selectAllPlayersToday } from '@/lib/allPlayersToday'
import { getGameForecasts } from '@/lib/artifacts'
import { loadSlateView, teamLogosOf, teamNamesOf, type SlateGames } from '@/lib/slateView'
import { toSlateGames } from '@/lib/slateGame'
import { publishedLabel, withRecentHistory } from '@/lib/todayDashboard'
import { selectTrendingPlayers } from '@/lib/trendingPlayers'

export const metadata = { title: 'Today' }
export const dynamic = 'force-static'

/** Published game days bundled into this page; the rest live on /games. */
const TODAY_DAYS = 14
/** Players listed in the day's player panel. */
const TODAY_PLAYERS = 40

/**
 * Today leads with the games: a date strip, compact game cards and the
 * standings beside them, with player and team search above, then Trending
 * Players and the day's players. The full player directory lives on /players.
 */
export default function HomePage() {
  const { days, slate, following, roster, history, props, searchPlayers } = loadSlateView()
  const generatedAt = getGameForecasts()?.generated_at
  const search = <TodaySearch players={searchPlayers} roster={roster && { season: roster.season, retrievedAt: roster.retrievedAt }} />

  // The current and next published days carry their players, so the page can
  // move to the new day at 1:00 AM ET with no rebuild. Lines are only ever
  // lines for that day's game ids.
  const latest = Object.values(history?.players ?? {}).flatMap((p) => p.observations.at(-1)?.date_utc ?? [])
    .sort((a, b) => Date.parse(a) - Date.parse(b)).at(-1)
  const players = (games: SlateGames) => {
    const data = selectAllPlayersToday(games, roster, history, props)
    const teamNames = teamNamesOf(games)
    const teams = new Set(Object.keys(teamNames))
    return <>
      <TrendingPlayers
        data={selectTrendingPlayers(teams, roster, history)}
        teamNames={teamNames}
        teamLogos={teamLogosOf(games)}
        published={history ? publishedLabel(history.generated_at) : null}
        through={latest ? publishedLabel(latest)?.split(',')[0] ?? null : null}
      />
      <TodayPlayers total={data.players.length} teamNames={teamNames}
        data={{ ...data, players: data.players.slice(0, TODAY_PLAYERS).map((p) => withRecentHistory(p, history)) }} />
    </>
  }
  const start = slate ? days.indexOf(slate) : -1
  const bundled = start === -1 ? [] : days.slice(start, start + TODAY_DAYS)

  return (
    <div>
      <header className="mb-4 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div>
          <h1 className="text-2xl">Today</h1>
          {generatedAt ? (
            <p className="mt-1 font-numeric text-[11px] text-[var(--text-tertiary)]">
              Schedule published {publishedLabel(generatedAt)}
            </p>
          ) : null}
        </div>
        <div className="w-full min-w-0 sm:max-w-[420px] sm:flex-1 [&>section]:mb-0">{search}</div>
      </header>

      {slate ? (
        <DailySlate
          compact
          games={toSlateGames(bundled.flatMap(([, games]) => games))}
          initialDay={slate[0]}
          through={bundled.at(-1)![0]}
          aside={<StandingsPanel />}
          dayViews={{
            [slate[0]]: players(slate[1]),
            ...(following ? { [following[0]]: players(following[1]) } : {}),
          }}
        />
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_280px] lg:items-start">
          <section className="card p-4" aria-labelledby="home-unavailable">
            <h2 id="home-unavailable" className="text-sm">No slate published</h2>
            <p className="mt-2 text-sm text-[var(--text-secondary)]">No games are scheduled in this publication.</p>
            <Link prefetch={false} href="/games" className="mt-2 inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">Browse daily slates →</Link>
          </section>
          <StandingsPanel />
        </div>
      )}
    </div>
  )
}
