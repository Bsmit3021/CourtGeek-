import { EvidencePanel } from '@/components/evidence/EvidencePanel'
import { Disclosure } from '@/components/primitives/Disclosure'
import { DailySlate } from '@/components/schedule/DailySlate'
import { SeasonCalendar } from '@/components/schedule/SeasonCalendar'
import { StandingsPanel } from '@/components/standings/StandingsPanel'
import {
  getGameForecasts,
  getSeasonProjections,
  groupByDay,
  groupByWeek,
} from '@/lib/artifacts'
import { selectSlateIndex } from '@/lib/slate'
import { toSlateGames } from '@/lib/slateGame'
import { stamp } from '@/lib/format'
import { easternDay } from '@/lib/courtside'
import Link from 'next/link'

export const metadata = { title: 'Games' }
export const dynamic = 'force-static'

/** A shareable daily slate leads; weekly calendars mount when requested. */
export default function GamesPage() {
  const forecasts = getGameForecasts()
  const projections = getSeasonProjections()

  if (!forecasts || !forecasts.games.length) {
    return (
      <div className="card p-6">
        <h1 className="text-sm">No forecasts published</h1>
        <p className="mt-2 text-xs leading-relaxed text-[var(--text-tertiary)]">
          Game probabilities are unavailable in this snapshot. Check back after the next published forecast.
        </p>
      </div>
    )
  }

  // Open on the same Eastern-date slate Today shows (lib/slate.ts); ?date= still overrides.
  const days = groupByDay(forecasts.games)
  const slateIndex = selectSlateIndex(days, new Date())
  const initialDay = slateIndex === -1 ? easternDay(forecasts.games[0].date_utc) : days[slateIndex][0]
  // One list for both views, so the calendar refers to the games already sent.
  const games = toSlateGames(forecasts.games)
  const weeks = groupByWeek(games, forecasts.season_start)
  const anchored = weeks[0]?.anchored ?? false

  return (
    <div>
      <header className="mb-4">
        <p className="eyebrow">Season {forecasts.season - 1}–{String(forecasts.season).slice(-2)}</p>
        <h1 className="mt-1 text-2xl">Games</h1>
        <p className="mt-1 font-numeric text-[11px] text-[var(--text-tertiary)]">Forecast published {stamp(forecasts.generated_at)} · {forecasts.n_games.toLocaleString()} scheduled games</p>
      </header>

      <div className="mb-6">
        <DailySlate games={games} initialDay={initialDay} aside={<StandingsPanel />} />
      </div>

      <SeasonCalendar weeks={weeks} />

      {!anchored ? (
        <p className="mb-6 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
          Week numbers count from the earliest published fixture, not the season opener.
        </p>
      ) : null}

      <EvidencePanel measured={projections?.measured} />

      <Disclosure title="Forecast details" className="mt-2">
        <p className="font-numeric">Model version {forecasts.model_version} · generated {stamp(forecasts.generated_at)}</p>
        {forecasts.trained_through ? <p className="font-numeric">Results used through {stamp(forecasts.trained_through)}</p> : null}
      </Disclosure>
    </div>
  )
}
