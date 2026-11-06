import { notFound } from 'next/navigation'

import { BackLink } from '@/components/primitives/BackLink'
import { StatTile } from '@/components/primitives/StatTile'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import { TeamSchedule } from '@/components/schedule/TeamSchedule'
import { TeamRecord } from '@/components/teams/TeamRecord'
import { TeamRoster } from '@/components/teams/TeamRoster'
import { getGameForecasts, getPowerRatings, getSeasonProjections } from '@/lib/artifacts'
import { getRosterIndex } from '@/lib/courtgeekRosterIndex'
import { pct } from '@/lib/format'
import { getSeason } from '@/lib/history'
import { currentSeason } from '@/lib/standings'
import { teamSeasonSchedule } from '@/lib/teamSchedule'

export const dynamic = 'force-static'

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

  const projection = getSeasonProjections()?.teams.find((t) => t.team_id === team.team_id)

  // The season the site is on, by the same rule the standings use. Forecasts and
  // the archive only count when they are for it.
  const season = currentSeason(new Date())
  const forecasts = getGameForecasts()
  const meta = new Map(ratings.teams.map((t) => [t.abbreviation, t]))
  const schedule = teamSeasonSchedule({
    archive: getSeason(season)?.games ?? [],
    forecasts: forecasts?.season === season ? forecasts.games : [],
    teamId: team.team_id,
    season,
    opponentMeta: (abbreviation) => meta.get(abbreviation),
  })

  const rosterIndex = getRosterIndex()
  const roster = rosterIndex?.players.filter((player) => player.team === team.abbreviation) ?? []

  return (
    <div>
      <header className="mb-6">
        <BackLink href="/" label="Today" />
        <div className="mt-3 flex items-center gap-4">
          <TeamLogo logo={team.logo} abbreviation={team.abbreviation} name={team.name} size={56} />
          <div>
            <h1 className="text-2xl">{team.name}</h1>
            <p className="mt-1 font-numeric text-xs text-[var(--text-tertiary)]">{team.abbreviation} · {team.conference}</p>
          </div>
        </div>
        <nav aria-label="Team sections" className="mt-3 flex flex-wrap gap-x-4 gap-y-1 border-t border-[var(--border-color)] pt-2 font-numeric text-xs text-[var(--accent-info)]">
          <a href="#team-schedule" className="inline-flex min-h-[44px] items-center underline underline-offset-4">Schedule</a>
          <a href="#team-players" className="inline-flex min-h-[44px] items-center underline underline-offset-4">Roster</a>
        </nav>
      </header>

      <TeamRecord abbreviation={team.abbreviation} />

      {projection ? (
        <section aria-label="Model projections" className="mb-8">
          <dl className="grid grid-cols-2 gap-3">
            <StatTile dl label="Playoff chance (model)" className="card p-3" valueClassName="mt-1 text-lg">{pct(projection.p_playoffs, 0)}</StatTile>
            <StatTile dl label="Title chance (model)" className="card p-3" valueClassName="mt-1 text-lg">{pct(projection.p_championship)}</StatTile>
          </dl>
        </section>
      ) : null}

      <TeamSchedule games={schedule} team={team.abbreviation}
        season={season} generatedAt={forecasts?.generated_at ?? null}
        trainedThrough={forecasts?.trained_through} />

      <TeamRoster
        team={team.abbreviation}
        players={roster}
        snapshot={rosterIndex && { season: rosterIndex.season, retrievedAt: rosterIndex.retrievedAt }}
        games={schedule}
      />
    </div>
  )
}
