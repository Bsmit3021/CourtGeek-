import { BetaForecastSection, type ObservedHistory } from '@/components/research/BetaForecast'
import { DISCLAIMER, loadBetaForecast } from '@/lib/betaForecast'
import { getPlayerHistoryArtifact } from '@/lib/courtgeekPlayerHistory'

export const dynamic = 'force-dynamic'
export const metadata = {
  title: 'Forecast Lab (beta)',
  robots: { index: false, follow: false },
}

export default function ForecastLabPage() {
  const r = loadBetaForecast()
  if (r.status !== 'ok') {
    return (
      <div className="card p-6" data-testid="forecast-unavailable">
        <p className="eyebrow">{DISCLAIMER}</p>
        <h1 className="mt-2 text-xl">Forecast Lab</h1>
        <p className="mt-2 text-sm text-[var(--text-secondary)]">Forecasts are unavailable: {r.reason}</p>
      </div>
    )
  }
  // Observed games from the published player-history artifact, only for players on the page.
  const artifact = getPlayerHistoryArtifact()
  const history: ObservedHistory = {}
  for (const g of r.forecast.games) {
    for (const p of g.players) {
      const entry = artifact?.players[`espn:${p.athlete_id}`]
      if (entry) {
        history[p.athlete_id] = entry.observations.map(({ date_utc, minutes, pts, reb, ast }) => ({ date_utc, minutes, pts, reb, ast }))
      }
    }
  }
  return <BetaForecastSection forecast={r.forecast} history={history} />
}
