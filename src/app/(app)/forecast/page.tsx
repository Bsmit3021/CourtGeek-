import type { GamePublication } from '@/components/predictions/GamePanel'
import { PredictionsView } from '@/components/predictions/PredictionsView'
import { getGameForecasts, getLiveRecord } from '@/lib/artifacts'
import { easternDay } from '@/lib/courtside'
import { loadPublicForecast } from '@/lib/publicForecast'
import { loadDailyPropPerformance } from '@/lib/loadDailyPropPerformance'

export const metadata = { title: 'Predictions', description: 'NBA player projections and pre-game predictions, with their issue times and limits.' }
export const dynamic = 'force-static'

/** Days of upcoming game predictions carried onto the page; the rest are on Games. */
const DAYS_AHEAD = 14

/**
 * Published predictions, in two views.
 *
 * Player estimates reach the reader only as `PublicForecast`: the numbers,
 * ranges, issue times and reasons for what is withheld. Model hashes, gate
 * records and baselines stay in the research artifact because
 * `loadPublicForecast` builds the view field by field. No betting signal is
 * derived from any of it. Game predictions are the published game forecasts,
 * made before tip-off, with the scored record of saved ones as evidence.
 */
export default function PredictionsPage() {
  return <PredictionsView players={loadPublicForecast()} games={gamePublication()} performance={loadDailyPropPerformance()} />
}

function gamePublication(): GamePublication | null {
  const forecasts = getGameForecasts()
  if (!forecasts) return null
  const published = Date.parse(forecasts.generated_at)
  const first = easternDay(forecasts.generated_at)
  const last = easternDay(new Date(published + DAYS_AHEAD * 86_400_000).toISOString())
  // A prediction made after its game began is not a pre-game prediction.
  const games = forecasts.games
    .filter((g) => Date.parse(g.date_utc) > published && easternDay(g.date_utc) >= first && easternDay(g.date_utc) <= last)
    .map((g) => ({
      game_id: g.game_id, date_utc: g.date_utc, p_home: g.p_home, p_away: g.p_away, exp_margin: g.exp_margin,
      exp_total: g.exp_total, exp_home_score: g.exp_home_score, exp_away_score: g.exp_away_score,
      margin_sd: g.margin_sd, total_sd: g.total_sd,
      home: { abbreviation: g.home.abbreviation, name: g.home.name, logo: g.home.logo ?? null },
      away: { abbreviation: g.away.abbreviation, name: g.away.name, logo: g.away.logo ?? null },
    }))
  const record = getLiveRecord()
  return {
    generatedAt: forecasts.generated_at,
    trainedThrough: forecasts.trained_through ?? null,
    through: forecasts.games.some((g) => easternDay(g.date_utc) > last) ? last : null,
    games,
    record: record ? { n: record.n, model: record.model, margin: record.margin, total: record.total,
      paired_vs_market: record.paired_vs_market, median_lead_hours: record.median_lead_hours } : null,
  }
}
