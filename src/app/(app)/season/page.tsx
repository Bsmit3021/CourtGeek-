import { TodayTeams, type TodayTeam } from '@/components/today/TodayTeams'
import { getPowerRatings, getSeasonProjections } from '@/lib/artifacts'
import { DIVISIONS, DIVISION_ORDER } from '@/lib/divisions'
import { MATCHUP_OPPONENTS } from '@/lib/matchupOpponents'
import type { Conference } from '@/lib/standings'

export const metadata = { title: 'Teams' }
export const dynamic = 'force-static'

export default function SeasonPage() {
  const projections = getSeasonProjections()
  const ratings = getPowerRatings()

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

  return (
    <div>
      <TodayTeams teams={todayTeams} />
    </div>
  )
}
