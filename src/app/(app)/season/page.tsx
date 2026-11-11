import Link from 'next/link'

import { TeamLabel } from '@/components/primitives/TeamLogo'
import { TodayTeams, type TodayTeam } from '@/components/today/TodayTeams'
import { getPowerRatings, getSeasonProjections, type TeamProjection } from '@/lib/artifacts'
import { DIVISIONS, DIVISION_ORDER } from '@/lib/divisions'
import { num, pct, stamp } from '@/lib/format'
import { MATCHUP_OPPONENTS } from '@/lib/matchupOpponents'
import type { Conference } from '@/lib/standings'

export const metadata = { title: 'Season projection' }
export const dynamic = 'force-static'

const CONFERENCES = ['Eastern Conference', 'Western Conference'] as const

export default function SeasonPage() {
  const projections = getSeasonProjections()
  const ratings = getPowerRatings()
  const meta = new Map(
    (ratings?.teams ?? []).map((t) => [t.team_id, t]),
  )

  // All thirty come from the franchise table, so a missing artifact leaves a
  // card saying "unavailable" rather than a gap. The artifact's `team_id` is its
  // own numbering: the mark joins projections to franchises.
  const projectionById = new Map((projections?.teams ?? []).map((t) => [t.team_id, t]))
  const markByAbbreviation = new Map((ratings?.teams ?? []).map((t) => [t.abbreviation, t]))
  const todayTeams: TodayTeam[] = MATCHUP_OPPONENTS.map((team) => {
    const mark = markByAbbreviation.get(team.abbreviation)
    const projection = mark ? projectionById.get(mark.team_id) : undefined
    const division = DIVISIONS[team.abbreviation]
    return {
      abbreviation: team.abbreviation,
      name: team.name,
      conference: DIVISION_ORDER.find((c) => c.divisions.includes(division))!.short as Conference,
      logo: mark?.logo,
      pPlayoffs: projection?.p_playoffs ?? null,
      pTitle: projection?.p_championship ?? null,
    }
  })

  if (!projections) {
    return (
      <div>
        <TodayTeams teams={todayTeams} />
        <div className="card p-6">
          <h1 className="text-sm">No projection published</h1>
          <p className="mt-2 text-xs text-[var(--text-tertiary)]">
            Run <code className="font-numeric">forecast_season</code> to generate one.
          </p>
        </div>
      </div>
    )
  }

  const preseason = projections.games_played === 0

  return (
    <div>
      <TodayTeams teams={todayTeams} />

      <header className="mb-6">
        <p className="eyebrow">Season {projections.season}</p>
        <h1 className="mt-1 text-2xl">Projected standings</h1>
        <p className="mt-2 font-numeric text-[11px] text-[var(--text-tertiary)]">
          {projections.simulations.toLocaleString()} simulated seasons · {preseason ? 'preseason, ratings only' : `${projections.games_played.toLocaleString()} played, ${projections.games_remaining.toLocaleString()} left`} ·{' '}
          <Link href="/projections" className="text-[var(--accent-info)] hover:underline">Projections →</Link>
        </p>
      </header>

      {CONFERENCES.map((conference) => {
        const members = projections.teams
          .filter((t) => t.conference === conference)
          .sort((a, b) => b.wins - a.wins)
        if (!members.length) return null
        return (
          <section key={conference} className="mb-8">
            <h2 className="mb-3 text-sm">{conference}</h2>
            <div className="card overflow-x-auto">
              <table>
                <thead>
                  <tr>
                    <th scope="col">#</th>
                    <th scope="col">Team</th>
                    <th scope="col" className="numeric text-right">Proj. W-L</th>
                    <th scope="col" className="numeric text-right">Range</th>
                    <th scope="col" className="numeric text-right">Playoffs</th>
                    <th scope="col" className="numeric text-right">Play-in</th>
                    <th scope="col" className="numeric text-right">Conf.</th>
                    <th scope="col" className="numeric text-right">Title</th>
                  </tr>
                </thead>
                <tbody>
                  {members.map((team, index) => (
                    <Row
                      key={team.team_id}
                      team={team}
                      rank={index + 1}
                      logo={meta.get(team.team_id)?.logo}
                      abbreviation={meta.get(team.team_id)?.abbreviation}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )
      })}

      <p className="mt-4 font-numeric text-[10px] text-[var(--text-tertiary)]">
        model {projections.model_version} · generated {stamp(projections.generated_at)}
      </p>
    </div>
  )
}

function Row({
  team,
  rank,
  logo,
  abbreviation,
}: {
  team: TeamProjection
  rank: number
  logo?: string | null
  abbreviation?: string
}) {
  // Colour carries meaning only: the direct-playoff cut at 6 and the play-in
  // band at 10 are the two lines that decide a team's season.
  const tone =
    rank <= 6
      ? 'text-[var(--accent-primary)]'
      : rank <= 10
        ? 'text-[var(--accent-warn)]'
        : 'text-[var(--text-tertiary)]'

  return (
    <tr>
      <td className={`numeric ${tone}`}>{rank}</td>
      <td>
        {abbreviation ? (
          <Link
            href={`/teams/${abbreviation}`}
            className="text-[var(--text-primary)] hover:underline"
          >
            <TeamLabel logo={logo} abbreviation={abbreviation} name={team.name} />
          </Link>
        ) : (
          <span className="text-[var(--text-primary)]">{team.name}</span>
        )}
      </td>
      <td className="numeric text-right">
        {team.wins.toFixed(1)}–{team.losses.toFixed(1)}
      </td>
      <td className="numeric text-right text-[var(--text-tertiary)]">
        {num(team.wins_p10, 0)}–{num(team.wins_p90, 0)}
      </td>
      <td className="numeric text-right">{pct(team.p_playoffs, 0)}</td>
      <td className="numeric text-right text-[var(--text-tertiary)]">
        {pct(team.p_play_in, 0)}
      </td>
      <td className="numeric text-right">{pct(team.p_conference_title)}</td>
      <td className="numeric text-right text-[var(--text-primary)]">
        {pct(team.p_championship)}
      </td>
    </tr>
  )
}
