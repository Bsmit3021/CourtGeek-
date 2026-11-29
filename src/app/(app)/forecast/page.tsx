import { BetaForecastSection } from '@/components/research/BetaForecast'
import { loadPublicForecast } from '@/lib/publicForecast'

export const metadata = { title: 'Forecast' }
export const dynamic = 'force-static'

/**
 * The forecast page: the frozen LightGBM player-stat estimates for the published slate.
 *
 * These are experimental research estimates and the page says so, once, at the top: Step 8D.1
 * returned INCONCLUSIVE, and nothing here claims the models are validated. They are shown because
 * the owner decided to publish them as experimental, which is not a commercial licensing
 * clearance and is not claimed as one.
 *
 * What reaches the reader is `PublicForecast` and only that: the projections, their intervals and
 * the abstention reasons. The model hashes, the integrity gate, the quarantine, the warehouse and
 * forecast digests, the 8B baselines and the snapshot references stay in the research artifact,
 * because `loadPublicForecast` builds the view field by field rather than hiding fields.
 *
 * No Action Pill and no OVER/UNDER signal: `getPlayerProjections('public')` still refuses a
 * `research_only` artifact on that surface, and nothing here goes near it. A projection is a
 * number; a signal would be a recommendation, and none of these models has earned one.
 */
export default function ForecastPage() {
  const read = loadPublicForecast()
  if (read.status !== 'ok') {
    return (
      <div className="card p-6" data-testid="forecast-unavailable">
        <p className="eyebrow">Forecast</p>
        <h1 className="mt-2 text-xl">Player projections</h1>
        <p className="mt-2 text-sm text-[var(--text-secondary)]">
          No projections are published right now: {read.reason}
        </p>
      </div>
    )
  }
  return <BetaForecastSection forecast={read.forecast} />
}
