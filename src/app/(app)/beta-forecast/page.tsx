import { BetaForecastSection } from '@/components/research/BetaForecast'
import { DISCLAIMER, loadBetaForecast } from '@/lib/betaForecast'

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
  return <BetaForecastSection forecast={r.forecast} />
}
