import Link from 'next/link'

import { ForecastBoard } from '@/components/forecast/ForecastBoard'
import { SlateRollover } from '@/components/today/SlateRollover'
import { selectAllPlayersToday } from '@/lib/allPlayersToday'
import { getPlayerProjections } from '@/lib/artifacts'
import { dayLabel } from '@/lib/format'
import { loadSlateView, teamNamesOf, type SlateGames } from '@/lib/slateView'

export const metadata = { title: 'Forecast' }
export const dynamic = 'force-static'

/**
 * The forecast board for the published slate.
 *
 * It reads the same slate loader as Today and Players, so the three pages
 * cannot disagree about which day it is, and it asks for projections on the
 * **public** surface. That is the gate: `getPlayerProjections` refuses a
 * `research_only` artifact there, so while the frozen protocol's own
 * evaluation says `action_pill_enabled: false` the lookup is absent, every
 * Action Pill reports that no projection is published, and nothing walks
 * around the Forecast Lab's authentication. The evidence under each row is
 * the posted line and the completed games, which are public.
 *
 * The wiring is here rather than waiting for that day: when a prospective
 * PASS publishes an authorized artifact, the lookup arrives and the pills
 * light up with no change to this page or to the board.
 */
export default function ForecastPage() {
  const { slate, following, roster, history, props } = loadSlateView()
  const projections = getPlayerProjections('public')

  const view = (day: string, games: SlateGames) => (
    <ForecastBoard
      data={selectAllPlayersToday(games, roster, history, props)}
      teamNames={teamNamesOf(games)}
      day={dayLabel(day)}
      projectionFor={projections.status === 'ok' ? projections.lookup : undefined}
    />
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
            <p className="eyebrow">Forecast</p>
            <h1 className="mt-1 text-2xl">Player projections</h1>
          </header>
          <section className="card mb-6 p-4" aria-labelledby="forecast-unavailable">
            <h2 id="forecast-unavailable" className="text-sm">No slate published</h2>
            <p className="mt-2 text-sm text-[var(--text-secondary)]">
              No games are scheduled in this publication, so there is nothing to
              forecast against.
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
