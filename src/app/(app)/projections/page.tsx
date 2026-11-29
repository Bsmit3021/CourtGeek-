import { headers } from 'next/headers'

import { ProjectionsTabs, type Tab } from '@/components/projections/ProjectionsTabs'
import { TeamProjections } from '@/components/projections/TeamProjections'
import { BetaForecastSection } from '@/components/research/BetaForecast'
import { PlayerProjectionsLocked } from '@/components/research/PlayerProjectionsLocked'
import { loadBetaForecast } from '@/lib/betaForecast'
import { forecastLabAccess } from '@/lib/forecastLabAccess'

export const metadata = { title: 'Projections' }
/*
 * Rendered per request, because what this page may contain depends on the request's own
 * credentials. The team view is public and unchanged; the player view is the Forecast Lab, whose
 * publication rights are not cleared, so its estimates must never reach an unauthorised reader.
 *
 * The access decision happens here, on the server, before the artifact is read at all: an
 * unauthorised response is built without ever loading the forecast, so there is nothing to leak
 * through the HTML, the flight payload, the client bundle or a cached copy. `middleware` makes
 * every response here `private, no-store`, so none is kept anywhere it could be handed on, and
 * challenges `?tab=players` so the locked tab can ask for credentials.
 */
export const dynamic = 'force-dynamic'

export default async function ProjectionsPage({
  searchParams,
}: {
  searchParams?: Promise<Record<string, string | string[] | undefined>>
}) {
  const requested = (await searchParams)?.tab
  const asked = Array.isArray(requested) ? requested[0] : requested
  const verdict = forecastLabAccess(
    (await headers()).get('authorization'),
    process.env.FORECAST_LAB_PASSWORD,
    process.env.NODE_ENV,
  )
  const forecast = verdict === 'allow' ? loadBetaForecast() : null
  const access = forecast?.status === 'ok' ? 'available' : 'locked'
  // A request that names a tab gets it, locked or not: `?tab=players` is how the locked tab asks
  // the server for credentials, and where the feature is simply not published it has to be able
  // to land on the panel that says so. Otherwise players lead when there is something to show,
  // and for a visitor who cannot see them the team view -- what the page is for -- opens instead.
  const initial: Tab =
    asked === 'players' ? 'players'
      : asked === 'team' ? 'team'
        : access === 'available' ? 'players' : 'team'

  return (
    <div>
      <header className="mb-5">
        <p className="eyebrow">CourtGeek</p>
        <h1 className="mt-1 text-2xl">Projections</h1>
      </header>

      <ProjectionsTabs
        access={access}
        initial={initial}
        players={
          forecast?.status === 'ok'
            ? <BetaForecastSection forecast={forecast.forecast} />
            : <PlayerProjectionsLocked
                reason={forecast?.status === 'unavailable' ? forecast.reason : null}
                canSignIn={verdict === 'challenge'}
              />
        }
        team={<TeamProjections />}
      />
    </div>
  )
}
