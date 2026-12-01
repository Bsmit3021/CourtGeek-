import Link from 'next/link'

import { ProjectionPreview } from '@/components/today/ProjectionPreview'
import { TodayBoard } from '@/components/today/TodayBoard'
import { TodayClock } from '@/components/today/TodayClock'
import { TrendingPlayers } from '@/components/today/TrendingPlayers'
import { TodaySearch } from '@/components/today/TodaySearch'
import { getGameForecasts } from '@/lib/artifacts'
import { previewGames } from '@/lib/projectionPreview'
import { loadPublicForecast } from '@/lib/publicForecast'
import { loadSlateView, teamLogosOf, teamNamesOf, type SlateGames } from '@/lib/slateView'
import { toSlateGames } from '@/lib/slateGame'
import { publishedLabel } from '@/lib/todayDashboard'
import { selectTrendingPlayers } from '@/lib/trendingPlayers'

export const metadata = { title: 'Today' }
export const dynamic = 'force-static'

/** Published game days bundled into this page; the rest live on /games. */
const TODAY_DAYS = 14

/**
 * Today leads with the games: a date strip and compact game cards with Trending
 * Players beside them, player and team search above, and a short preview of the
 * selected date's player projections under the games. Standings are
 * on /games; the full player directory is on /players.
 */
export default function HomePage() {
  const { days, slate, following, roster, history, searchPlayers } = loadSlateView()
  const generatedAt = getGameForecasts()?.generated_at
  const search = <TodaySearch players={searchPlayers} roster={roster && { season: roster.season, retrievedAt: roster.retrievedAt }} />

  // The current and next published days carry their Trending Players, so the
  // page can move to the new day at 1:00 AM ET with no rebuild.
  const latest = Object.values(history?.players ?? {}).flatMap((p) => p.observations.at(-1)?.date_utc ?? [])
    .sort((a, b) => Date.parse(a) - Date.parse(b)).at(-1)
  const trending = (games: SlateGames) => {
    const teamNames = teamNamesOf(games)
    return <TrendingPlayers
      data={selectTrendingPlayers(new Set(Object.keys(teamNames)), roster, history)}
      teamNames={teamNames}
      teamLogos={teamLogosOf(games)}
      published={history ? publishedLabel(history.generated_at) : null}
      through={latest ? publishedLabel(latest)?.split(',')[0] ?? null : null}
    />
  }
  const projections = loadPublicForecast()
  const preview = {
    games: projections.status === 'ok' ? previewGames(projections.forecast) : [],
    generatedAt: projections.status === 'ok' ? projections.forecast.generated_at_utc : null,
  }
  const start = slate ? days.indexOf(slate) : -1
  const bundled = start === -1 ? [] : days.slice(start, start + TODAY_DAYS)

  return (
    <div>
      <header className="mb-4 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div>
          <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <h1 className="text-2xl">Today</h1>
            <TodayClock />
          </div>
          {generatedAt ? (
            <p className="mt-1 font-numeric text-[11px] text-[var(--text-tertiary)]">
              Schedule published {publishedLabel(generatedAt)}
            </p>
          ) : null}
        </div>
        <div className="w-full min-w-0 sm:max-w-[420px] sm:flex-1 [&>section]:mb-0">{search}</div>
      </header>

      {slate ? (
        <TodayBoard
          compact
          preview={preview}
          games={toSlateGames(bundled.flatMap(([, games]) => games))}
          initialDay={slate[0]}
          through={bundled.at(-1)![0]}
          asideLabel="Trending players"
          dayAsides={{
            [slate[0]]: trending(slate[1]),
            ...(following ? { [following[0]]: trending(following[1]) } : {}),
          }}
        />
      ) : (
        <><section className="card p-4" aria-labelledby="home-unavailable">
          <h2 id="home-unavailable" className="text-sm">No slate published</h2>
          <p className="mt-2 text-sm text-[var(--text-secondary)]">No games are scheduled in this publication.</p>
          <Link prefetch={false} href="/games" className="mt-2 inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">Browse daily slates →</Link>
        </section>
        <ProjectionPreview {...preview} /></>
      )}
    </div>
  )
}
