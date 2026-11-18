/**
 * The published slate, loaded once for every page that shows it.
 *
 * Today and Players read the same four artifacts and pick the same day out
 * of them. Before this existed that selection was written out twice, which
 * is the kind of duplication that drifts: one page starts rolling over at
 * 1:00 AM ET and the other does not, and nothing fails until a reader sees
 * two different slates in one session.
 *
 * Server only — `getGameForecasts` and friends read files.
 */

import { getGameForecasts, groupByDay } from './artifacts'
import { getPlayerHistoryArtifact, type PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import { readPlayerPropsArtifact } from './courtgeekPlayerProps'
import { getRosterIndex, mergeSearchPlayers, type RosterIndex } from './courtgeekRosterIndex'
import { selectSlateIndex } from './slate'
import type { SearchPlayer } from './todaySearch'

type Days = ReturnType<typeof groupByDay>
export type SlateDay = Days[number]
export type SlateGames = SlateDay[1]

export interface SlateView {
  /** Every published day, oldest first. */
  days: Days
  /** The day on display, or undefined past the last published one. */
  slate: SlateDay | undefined
  /** The next published day, bundled so the browser can roll over to it. */
  following: SlateDay | undefined
  roster: RosterIndex | null
  history: PlayerHistoryArtifact | null
  props: ReturnType<typeof readPlayerPropsArtifact>
  /** Roster and history players merged for the search field. */
  searchPlayers: SearchPlayer[]
}

export function loadSlateView(now: Date = new Date()): SlateView {
  const forecasts = getGameForecasts()
  const days = forecasts ? groupByDay(forecasts.games) : []
  // The Eastern-date slate (lib/slate.ts); earlier days in the file are skipped.
  const slateIndex = selectSlateIndex(days, now)
  const history = getPlayerHistoryArtifact()
  const roster = getRosterIndex()

  const historyPlayers: SearchPlayer[] = Object.values(history?.players ?? {}).map((player) => ({
    id: player.identity.athlete_id,
    name: player.identity.display_name,
    shortName: player.identity.short_name,
    lastTeam: player.observations.at(-1)?.team_abbreviation ?? null,
  }))

  return {
    days,
    slate: slateIndex === -1 ? undefined : days[slateIndex],
    following: slateIndex === -1 ? undefined : days[slateIndex + 1],
    roster,
    history,
    props: readPlayerPropsArtifact(),
    searchPlayers: mergeSearchPlayers(historyPlayers, roster),
  }
}

/** Team names by abbreviation, from the forecast artifact's own blocks. */
export function teamNamesOf(games: SlateGames): Record<string, string> {
  return Object.fromEntries(games.flatMap((g) => [
    [g.home.abbreviation, g.home.name],
    [g.away.abbreviation, g.away.name],
  ]))
}

/** Published team marks. A side without one falls back to its abbreviation. */
export function teamLogosOf(games: SlateGames): Record<string, string | null> {
  return Object.fromEntries(games.flatMap((g) => [
    [g.home.abbreviation, g.home.logo ?? null],
    [g.away.abbreviation, g.away.logo ?? null],
  ]))
}
