/**
 * One "key player" per team for a Today game card, chosen from published data.
 *
 * **The rule (deterministic, no ranking model):**
 *
 * 1. Candidates are the team's current-roster players (roster index) with at
 *    least one published completed game (player history).
 * 2. Prefer candidates with a published sportsbook **points** line for this
 *    exact game (player_props.json). If none has one, every candidate is
 *    eligible and the card says no line is published.
 * 3. Pick the highest L5 points average — the mean of the points published
 *    in their last five completed games. Ties: more bookmakers listing the
 *    line, then the lower ESPN athlete id.
 *
 * The category is always PTS so the rule never chooses a stat to flatter a
 * player. The line shown is the one listed by the most bookmakers (ties: the
 * lower line) — an actual published line, never an average of lines. The L5
 * hit rate counts those same five games against that line; with no line it
 * is not shown. Nothing here is a projection.
 */

import { MARKET_PROP } from './courtgeekPlayerProps'
import type { RosterIndex } from './courtgeekRosterIndex'
import type { PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import { average, hitRate, type HitRate } from './propObservation'

export const KEY_PLAYER_WINDOW = 5

export interface KeyPlayer {
  athleteId: string
  name: string
  team: string
  category: 'PTS'
  /** The most-listed published points line, or null when none is published. */
  line: number | null
  books: number
  l5Average: number | null
  /** Published values in the L5 window (missing stats excluded). */
  l5Sample: number
  l5Hit: HitRate | null
}

export interface KeyPlayers {
  away: KeyPlayer | null
  home: KeyPlayer | null
  /** When the odds file was published, for the client's staleness label. */
  oddsGeneratedAt: string | null
}

interface PropsFile {
  schema_version: number
  generated_at: string
  players: Record<string, Array<{ game_id: string; market: string; line: number }>>
}

function pointsLines(file: PropsFile | null, athleteId: string, gameId: string): number[] {
  return (file?.players[athleteId] ?? [])
    .filter((r) => r.game_id === gameId && MARKET_PROP[r.market] === 'pts' && Number.isFinite(r.line))
    .map((r) => r.line)
}

/** The line most bookmakers list; ties go to the lower line. */
export function mostListedLine(lines: number[]): { line: number; books: number } | null {
  const counts = new Map<number, number>()
  for (const line of lines) counts.set(line, (counts.get(line) ?? 0) + 1)
  let best: { line: number; books: number } | null = null
  for (const [line, books] of Array.from(counts)) {
    if (!best || books > best.books || (books === best.books && line < best.line)) best = { line, books }
  }
  return best
}

export function selectKeyPlayer(
  team: string,
  gameId: string,
  roster: RosterIndex | null,
  history: PlayerHistoryArtifact | null,
  props: PropsFile | null,
): KeyPlayer | null {
  if (!roster || !history) return null
  const candidates = roster.players.flatMap((row) => {
    if (row.team !== team) return []
    const games = history.players[`espn:${row.id}`]?.observations ?? []
    if (!games.length) return []
    const values = games.slice(-KEY_PLAYER_WINDOW).map((o) => o.pts)
    const listed = mostListedLine(pointsLines(props, row.id, gameId))
    return [{ row, values, mean: average(values), listed }]
  }).filter((c) => c.mean !== null)
  const withLines = candidates.filter((c) => c.listed)
  const pool = withLines.length ? withLines : candidates
  const pick = pool.sort((a, b) =>
    b.mean! - a.mean! || (b.listed?.books ?? 0) - (a.listed?.books ?? 0) || Number(a.row.id) - Number(b.row.id))[0]
  if (!pick) return null
  return {
    athleteId: pick.row.id, name: pick.row.name, team, category: 'PTS',
    line: pick.listed?.line ?? null, books: pick.listed?.books ?? 0,
    l5Average: pick.mean, l5Sample: pick.values.filter((v) => v !== null).length,
    l5Hit: pick.listed ? hitRate(pick.values, pick.listed.line) : null,
  }
}

export function keyPlayersFor(
  game: { game_id: string; home: { abbreviation: string }; away: { abbreviation: string } },
  roster: RosterIndex | null,
  history: PlayerHistoryArtifact | null,
  rawProps: unknown,
): KeyPlayers {
  const file = rawProps as PropsFile | null
  const props = file && file.schema_version === 1 && typeof file.players === 'object' ? file : null
  return {
    away: selectKeyPlayer(game.away.abbreviation, game.game_id, roster, history, props),
    home: selectKeyPlayer(game.home.abbreviation, game.game_id, roster, history, props),
    oddsGeneratedAt: props?.generated_at ?? null,
  }
}
