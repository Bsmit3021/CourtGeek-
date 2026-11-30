/**
 * Whether the published head-to-head figures still describe the ratings the site
 * serves. `matchups.json` is rebuilt on its own schedule, so its age alone says
 * nothing: it is current only if it is for the same season and every team's
 * rating equals the published power rating. Anything unverifiable is not current.
 */

import type { PowerRatings } from './artifacts'
import type { Matchups } from './history'

export function matchupsAreCurrent(matchups: Matchups, ratings: PowerRatings | null): boolean {
  if (!ratings?.teams.length || matchups.season !== ratings.season) return false
  // Both publishers round ratings to one decimal.
  return ratings.teams.every((team) => {
    const used = matchups.elo[team.abbreviation]
    return used !== undefined && Math.abs(used - team.elo) < 0.05
  })
}
