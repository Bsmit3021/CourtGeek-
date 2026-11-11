import Link from 'next/link'

import { BarLadder, type BarLadderRow } from '@/components/charts/BarLadder'
import { ProjectedFinishChart } from '@/components/charts/ProjectedFinishChart'
import { TitleRaceChart } from '@/components/charts/TitleRaceChart'
import { EvidencePanel } from '@/components/evidence/EvidencePanel'
import { AwardWatchlists } from '@/components/projections/AwardWatchlists'
import { MvpWatchlist } from '@/components/today/MvpWatchlist'
import { getPowerRatings, getSeasonProjections } from '@/lib/artifacts'
import { getMvpWatchlist } from '@/lib/courtgeekMvpWatchlist'
import { pct, stamp } from '@/lib/format'
import { getLiveTitleRace, getSeasonTitleRace, getSeasonsIndex } from '@/lib/history'

export const metadata = { title: 'Projections' }
export const dynamic = 'force-static'

const CONFERENCES = ['Eastern Conference', 'Western Conference'] as const

/**
 * Forward-looking views: award watchlists first, then the season simulation.
 * Standings live on /season and are not repeated here.
 */
export default function ProjectionsPage() {
  const projections = getSeasonProjections()
  const ratings = getPowerRatings()
  const race = getLiveTitleRace()
  const brand = new Map((ratings?.teams ?? []).map((t) => [t.team_id, t]))
  // A live line needs two points; until then the latest completed season is drawn, labelled a backtest.
  const replayable = (getSeasonsIndex()?.seasons ?? []).map((s) => s.season).sort((a, b) => b - a)
    .map((season) => getSeasonTitleRace(season)).find(Boolean)
  const liveRace = race && race.checkpoints.length >= 2 ? race : null
  const shownRace = liveRace ?? replayable ?? null

  const contenders = projections ? [...projections.teams].sort((a, b) => b.p_championship - a.p_championship).slice(0, 8) : []
  const topOdds = contenders[0]?.p_championship || 1
  const oddsRows: BarLadderRow[] = contenders.map((team) => {
    const mark = brand.get(team.team_id)
    return {
      key: String(team.team_id), href: mark ? `/teams/${mark.abbreviation}` : undefined, logo: mark?.logo,
      abbreviation: mark?.abbreviation, name: team.name, label: mark?.abbreviation ?? team.name,
      caption: `${team.wins.toFixed(1)} W · ${pct(team.p_playoffs, 0)} playoffs`,
      fill: team.p_championship / topOdds, value: pct(team.p_championship),
    }
  })
  const rated = ratings?.teams ?? []
  const best = rated[0]?.elo ?? 1500
  const worst = rated[rated.length - 1]?.elo ?? 1500
  const span = Math.max(best - worst, 1)
  const ratingRows: BarLadderRow[] = rated.slice(0, 8).map((team) => ({
    key: String(team.team_id), href: `/teams/${team.abbreviation}`, logo: team.logo, abbreviation: team.abbreviation,
    name: team.name, label: team.abbreviation, caption: team.conference?.replace(' Conference', ''),
    fill: (team.elo - worst) / span, value: String(Math.round(team.elo)), rank: team.rank,
  }))

  return (
    <div>
      <header className="mb-5">
        <p className="eyebrow">{projections ? `Season ${projections.season}` : 'CourtGeek'}</p>
        <h1 className="mt-1 text-2xl">Projections</h1>
      </header>

      <MvpWatchlist watchlist={getMvpWatchlist()} />
      <AwardWatchlists />

      {projections ? <>
        <div className="mb-8 grid gap-6 lg:grid-cols-2">
          {oddsRows.length ? <section>
            <div className="mb-3 flex items-baseline justify-between gap-2">
              <h2 className="text-sm">Title odds</h2>
              <span className="font-numeric text-[10px] text-[var(--text-tertiary)]" title="Each simulated season holds one correlated strength offset per team for all 82 games.">
                {projections.simulations.toLocaleString()} simulations · <Link href="/about#simulation" className="text-[var(--accent-info)] hover:underline">method</Link>
              </span>
            </div>
            <BarLadder rows={oddsRows} ariaLabel="Championship odds, top eight" />
          </section> : null}
          {ratingRows.length ? <section>
            <h2 className="mb-3 text-sm">Power ratings</h2>
            <BarLadder rows={ratingRows} ariaLabel="Power ratings, top eight" />
          </section> : null}
        </div>

        <section className="mb-8">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-sm">Where the season finishes</h2>
            <span className="font-numeric text-[10px] text-[var(--text-tertiary)]">
              {projections.games_played === 0 ? 'Preseason · ratings only' : `${projections.games_played.toLocaleString()} played · ${projections.games_remaining.toLocaleString()} left`}
            </span>
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            {CONFERENCES.map((conference) => {
              const rows = projections.teams.filter((t) => t.conference === conference).map((t) => ({
                abbreviation: brand.get(t.team_id)?.abbreviation ?? t.name, name: t.name, wins: t.wins,
                low: t.wins_p10, high: t.wins_p90, p_playoffs: t.p_playoffs,
              }))
              if (rows.length < 2) return null
              return <div key={conference} className="card p-4">
                <h3 className="mb-3 text-xs text-[var(--text-secondary)]">{conference}</h3>
                <ProjectedFinishChart rows={rows} label={conference} />
              </div>
            })}
          </div>
        </section>

        {shownRace ? <section className="mb-8">
          <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
            <h2 className="text-sm">{liveRace ? 'The title race' : `How the title race moves · ${shownRace.season - 1}-${String(shownRace.season).slice(2)}`}</h2>
            {liveRace
              ? <span className="font-numeric text-[10px] uppercase tracking-[0.12em] text-[var(--accent-primary)]">Live · published in advance</span>
              : <span className="font-numeric text-[10px] uppercase tracking-[0.12em] text-[var(--accent-warn)]" title="This season's line starts once it has two daily points; until then the latest completed season is re-simulated at ten-day checkpoints from ratings that never saw the future.">Backtest</span>}
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            {CONFERENCES.map((conference) => <div key={conference} className="card p-4">
              <h3 className="mb-3 text-xs text-[var(--text-secondary)]">{conference}</h3>
              <TitleRaceChart race={shownRace} conference={conference} />
            </div>)}
          </div>
        </section> : null}

        <EvidencePanel measured={projections.measured} />
        <p className="mt-4 font-numeric text-[10px] text-[var(--text-tertiary)]">model {projections.model_version} · generated {stamp(projections.generated_at)}</p>
      </> : <p role="status" className="card p-4 text-sm text-[var(--text-secondary)]">No season projection is published.</p>}
    </div>
  )
}
