import Link from 'next/link'

import { BarLadder, type BarLadderRow } from '@/components/charts/BarLadder'
import { ProjectedFinishChart } from '@/components/charts/ProjectedFinishChart'
import { TitleRaceChart } from '@/components/charts/TitleRaceChart'
import { EvidencePanel } from '@/components/evidence/EvidencePanel'
import { AwardWatchlists } from '@/components/projections/AwardWatchlists'
import { ProjectionStamp } from '@/components/projections/ProjectionStamp'
import { MvpWatchlist } from '@/components/today/MvpWatchlist'
import { getPowerRatings, getSeasonProjections } from '@/lib/artifacts'
import { getMvpWatchlist } from '@/lib/courtgeekMvpWatchlist'
import { pct, stamp } from '@/lib/format'
import { getLiveTitleRace, getSeasonTitleRace, getSeasonsIndex } from '@/lib/history'

const CONFERENCES = ['Eastern Conference', 'Western Conference'] as const

export function TeamProjections() {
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
      caption: `Playoffs ${pct(team.p_playoffs, 0)}`,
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

  const sections = [
    ...(oddsRows.length ? [['#championship', 'Championship']] : []),
    ...(projections ? [['#projected-wins', 'Projected wins']] : []),
    ...(projections && shownRace ? [['#conference-race', 'Conference title']] : []),
    ...(projections && ratingRows.length ? [['#power-ratings', 'Ratings']] : []),
    ...(projections ? [['#evidence', 'Evidence']] : []),
    ['#awards', 'Awards'],
  ]

  return (
    <div>
      <nav aria-label="Projection sections" className="mb-4 flex flex-wrap gap-x-5 border-y border-[var(--border-color)] text-xs">
        {sections.map(([href, label]) => <a key={href} href={href} className="inline-flex min-h-[44px] items-center text-[var(--accent-info)] underline underline-offset-4">{label}</a>)}
      </nav>

      {projections ? <>
        <div className="mb-4">
          <ProjectionStamp season={projections.season} simulations={projections.simulations} gamesPlayed={projections.games_played}
            gamesRemaining={projections.games_remaining} generatedAt={projections.generated_at} />
        </div>

        {oddsRows.length ? <section id="championship" aria-labelledby="championship-title" className="mb-8 max-w-2xl scroll-mt-20">
          <h2 id="championship-title" className="text-sm">Championship chances</h2>
          <p className="mb-3 mt-1 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            Chance of winning the NBA title: the top {oddsRows.length} of {projections.teams.length} teams, with each one’s chance of reaching the playoffs.
          </p>
          <BarLadder rows={oddsRows} ariaLabel={`Championship chances, top ${oddsRows.length}`} />
          <Link href="/season#projected-standings" prefetch={false} className="mt-1 inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
            All {projections.teams.length} teams: projected standings and playoff chances →
          </Link>
        </section> : null}

        <section id="projected-wins" aria-labelledby="projected-wins-title" className="mb-8 scroll-mt-20">
          <h2 id="projected-wins-title" className="mb-3 text-sm">Projected wins</h2>
          <div className="grid gap-4 lg:grid-cols-2">
            {CONFERENCES.map((conference) => {
              const rows = projections.teams.filter((t) => t.conference === conference).map((t) => ({
                abbreviation: brand.get(t.team_id)?.abbreviation ?? t.name, name: t.name, wins: t.wins,
                low: t.wins_p10, high: t.wins_p90, p_playoffs: t.p_playoffs,
              }))
              if (rows.length < 2) return null
              return <div key={conference} className="card min-w-0 p-3 sm:p-4">
                <h3 className="mb-3 text-xs text-[var(--text-secondary)]">{conference}</h3>
                <ProjectedFinishChart rows={rows} label={conference} />
              </div>
            })}
          </div>
        </section>

        {shownRace ? <section id="conference-race" aria-labelledby="conference-race-title" className="mb-8 scroll-mt-20">
          <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
            <h2 id="conference-race-title" className="text-sm">Conference title chances over time · {shownRace.season - 1}–{String(shownRace.season).slice(2)}</h2>
            {liveRace
              ? <span className="font-numeric text-[10px] uppercase tracking-[0.12em] text-[var(--text-secondary)]">Recorded as the season went</span>
              : <span className="font-numeric text-[10px] uppercase tracking-[0.12em] text-[var(--accent-warn)]">Backtest</span>}
          </div>
          <p className="mb-3 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            {liveRace ? 'Each point is the chance of winning the conference as published on that date.'
              : 'A past season re-simulated afterwards at checkpoints. A live line appears once this season has two points.'}
          </p>
          <div className="grid gap-4 lg:grid-cols-2">
            {CONFERENCES.map((conference) => <div key={conference} className="card min-w-0 p-3 sm:p-4">
              <h3 className="mb-3 text-xs text-[var(--text-secondary)]">{conference}</h3>
              <TitleRaceChart race={shownRace} conference={conference} />
            </div>)}
          </div>
        </section> : null}

        {ratingRows.length ? <section id="power-ratings" aria-labelledby="power-ratings-title" className="mb-8 max-w-2xl scroll-mt-20">
          <h2 id="power-ratings-title" className="text-sm">Power ratings</h2>
          <p className="mb-3 mt-1 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            Top {ratingRows.length} teams by strength rating, built from past results (higher is stronger). A rating is not a record or a probability.
          </p>
          <BarLadder rows={ratingRows} ariaLabel={`Power ratings, top ${ratingRows.length}`} />
        </section> : null}

        <div id="evidence" className="mb-8 scroll-mt-20 [&>section]:mt-0">
          <EvidencePanel measured={projections.measured} note="These checks score single-game win predictions. They do not test the season simulation." />
        </div>
      </> : <p role="status" className="card mb-8 p-4 text-sm text-[var(--text-secondary)]">No season projection is published.</p>}

      <div id="awards" className="scroll-mt-20">
        <MvpWatchlist watchlist={getMvpWatchlist()} />
        <AwardWatchlists />
      </div>

      {projections ? <p className="mt-4 font-numeric text-[10px] text-[var(--text-tertiary)]">Model version {projections.model_version} · generated {stamp(projections.generated_at)}</p> : null}
    </div>
  )
}
