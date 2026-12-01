import Link from 'next/link'

import { BarLadder, type BarLadderRow } from '@/components/charts/BarLadder'
import { ProjectedFinishChart } from '@/components/charts/ProjectedFinishChart'
import { TitleRaceChart } from '@/components/charts/TitleRaceChart'
import { EvidencePanel } from '@/components/evidence/EvidencePanel'
import { Disclosure } from '@/components/primitives/Disclosure'
import { AwardWatchlists } from '@/components/projections/AwardWatchlists'
import { ProjectionStamp } from '@/components/projections/ProjectionStamp'
import { StrengthRankings } from '@/components/projections/StrengthRankings'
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
  const ranked = (ratings?.teams ?? []).slice(0, 8)

  const sections = [
    ...(oddsRows.length ? [['#championship', 'Championship']] : []),
    ...(projections ? [['#projected-wins', 'Projected wins']] : []),
    ...(projections && ranked.length ? [['#power-ratings', 'Team strength']] : []),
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

        {ranked.length ? <section id="power-ratings" aria-labelledby="power-ratings-title" className="mb-8 max-w-2xl scroll-mt-20">
          <h2 id="power-ratings-title" className="text-sm">Team strength rankings</h2>
          <p className="mb-3 mt-1 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            Top {ranked.length} teams by strength from past results. A ranking is not a record or a probability.
          </p>
          <StrengthRankings teams={ranked} ariaLabel={`Team strength rankings, top ${ranked.length}`} />
        </section> : null}

        <div id="evidence" className="mb-8 scroll-mt-20 [&>section]:mt-0">
          <EvidencePanel measured={projections.measured} note="These checks score single-game win predictions. They do not test the season simulation." />
        </div>
      </> : <p role="status" className="card mb-8 p-4 text-sm text-[var(--text-secondary)]">No season projection is published.</p>}

      <div id="awards" className="scroll-mt-20">
        <MvpWatchlist watchlist={getMvpWatchlist()} />
        <AwardWatchlists />
      </div>

      {projections && shownRace ? <details id="conference-race" className="card mt-4 scroll-mt-20 px-4 py-1">
        <summary className="min-h-[44px] cursor-pointer py-3 text-sm text-[var(--text-secondary)]">
          Conference title history · {shownRace.season - 1}–{String(shownRace.season).slice(2)}{' '}
          {liveRace
            ? <span className="ml-2 text-[10px]">Recorded as the season went</span>
            : <span className="ml-2 text-[10px] text-[var(--accent-warn)]">Backtest</span>}
        </summary>
        <p className="mb-3 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
          {liveRace ? 'Each point is the chance of winning the conference as published on that date.'
            : 'A past season re-simulated afterwards at checkpoints. A live line appears once this season has two points.'}
        </p>
        <div className="mb-3 grid gap-4 lg:grid-cols-2">
          {CONFERENCES.map((conference) => <div key={conference} className="min-w-0">
            <h3 className="mb-3 text-xs text-[var(--text-secondary)]">{conference}</h3>
            <TitleRaceChart race={shownRace} conference={conference} />
          </div>)}
        </div>
      </details> : null}

      {projections ? <Disclosure title="Forecast details" className="mt-2">
        <p className="font-numeric">Model version {projections.model_version} · generated {stamp(projections.generated_at)}</p>
      </Disclosure> : null}
    </div>
  )
}
