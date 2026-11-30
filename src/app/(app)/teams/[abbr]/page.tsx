import Link from 'next/link'
import { notFound } from 'next/navigation'

import { BackLink } from '@/components/primitives/BackLink'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import { TeamSchedule } from '@/components/schedule/TeamSchedule'
import { TeamPerformance } from '@/components/teams/TeamPerformance'
import { TeamProjection } from '@/components/teams/TeamProjection'
import { TeamRecord } from '@/components/teams/TeamRecord'
import { TeamRoster } from '@/components/teams/TeamRoster'
import { getGameForecasts, getLiveRecord, getPowerRatings, getSeasonProjections } from '@/lib/artifacts'
import { getPlayerHistoryArtifact, playerHistoryFreshness } from '@/lib/courtgeekPlayerHistory'
import { getRosterIndex } from '@/lib/courtgeekRosterIndex'
import { getSeason } from '@/lib/history'
import { getIngestionHealth } from '@/lib/ingestion'
import { playerForm } from '@/lib/playerDirectory'
import { currentSeason } from '@/lib/standings'
import { teamPerformance } from '@/lib/teamPerformance'
import { teamSeasonSchedule } from '@/lib/teamSchedule'

export const dynamic = 'force-static'

const link = 'inline-flex min-h-[44px] items-center underline underline-offset-4'

export function generateStaticParams() {
  const ratings = getPowerRatings()
  return (ratings?.teams ?? []).map((t) => ({ abbr: t.abbreviation }))
}

export async function generateMetadata({
  params,
}: {
  params: Promise<{ abbr: string }>
}) {
  const { abbr } = await params
  const team = getPowerRatings()?.teams.find(
    (t) => t.abbreviation.toLowerCase() === abbr.toLowerCase(),
  )
  return { title: team?.name ?? abbr }
}

export default async function TeamPage({
  params,
}: {
  params: Promise<{ abbr: string }>
}) {
  const { abbr } = await params
  const key = abbr.toUpperCase()

  const ratings = getPowerRatings()
  const team = ratings?.teams.find((t) => t.abbreviation.toUpperCase() === key)
  if (!team || !ratings) notFound()

  const projections = getSeasonProjections()
  // The season the site is on, by the same rule the standings use. Forecasts and
  // the archive only count when they are for it.
  const season = currentSeason(new Date())
  const forecasts = getGameForecasts()
  const meta = new Map(ratings.teams.map((t) => [t.abbreviation, t]))
  const archive = getSeason(season)
  const schedule = teamSeasonSchedule({
    archive: archive?.games ?? [],
    forecasts: forecasts?.season === season ? forecasts.games : [],
    teamId: team.team_id,
    season,
    opponentMeta: (abbreviation) => meta.get(abbreviation),
  })

  const rosterIndex = getRosterIndex()
  const roster = rosterIndex?.players.filter((player) => player.team === team.abbreviation) ?? []
  // Averages only from this season's history; another season's reads as unpublished.
  const published = getPlayerHistoryArtifact()
  const history = published && Object.values(published.players).some((player) => player.observations.some((row) => row.season === season)) ? published : null
  const forms = history ? Object.fromEntries(roster.map((player) => [player.id, playerForm({ athleteId: player.id }, history)])) : {}
  const freshness = history
    ? playerHistoryFreshness(history, { finals: getLiveRecord()?.games ?? null, ingestion: getIngestionHealth() })
    : null

  return (
    <div>
      <header className="mb-6">
        <BackLink href="/season" label="Teams" />
        <div className="mt-3 flex items-center gap-4">
          <TeamLogo logo={team.logo} abbreviation={team.abbreviation} name={team.name} size={56} />
          <div className="min-w-0">
            <h1 className="text-2xl">{team.name}</h1>
            <p className="mt-1 font-numeric text-xs text-[var(--text-tertiary)]">{team.abbreviation} · {team.conference}</p>
          </div>
        </div>
        <nav aria-label="Team sections" className="mt-3 flex flex-wrap gap-x-4 gap-y-1 border-t border-[var(--border-color)] pt-2 text-xs text-[var(--accent-info)]">
          <a href="#team-record" className={link}>Record</a>
          <a href="#team-performance" className={link}>Performance</a>
          <a href="#team-projection" className={link}>Projection</a>
          <a href="#team-schedule" className={link}>Schedule</a>
          <a href="#team-players" className={link}>Roster</a>
          <Link href={{ pathname: '/predict', query: { home: team.abbreviation } }} prefetch={false} className={link}>Head-to-head</Link>
        </nav>
      </header>

      <TeamRecord abbreviation={team.abbreviation} />

      <TeamPerformance performance={teamPerformance(archive, team.team_id)} season={season} />

      <TeamProjection projections={projections?.season === season ? projections : null} teamId={team.team_id} />

      <TeamSchedule games={schedule} team={team.abbreviation}
        season={season} generatedAt={forecasts?.generated_at ?? null}
        trainedThrough={forecasts?.trained_through} />

      <TeamRoster
        team={team.abbreviation}
        players={roster}
        snapshot={rosterIndex && { season: rosterIndex.season, retrievedAt: rosterIndex.retrievedAt }}
        games={schedule}
        forms={forms}
        freshness={freshness}
      />
    </div>
  )
}
