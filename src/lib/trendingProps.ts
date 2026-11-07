/**
 * "Trending Player Props": up to five players on the displayed slate whose
 * completed-game history has cleared their published main line most often.
 *
 * **The rule (deterministic; no model, no volume data):**
 *
 * 1. Only odds for games on the displayed slate, matched by CourtGeek game id,
 *    for games that have not tipped off when the page is built. Odds for any
 *    other date are never read.
 * 2. Markets: PTS, REB, AST. For each player and market the **main line** is
 *    the line listed by the most bookmakers (ties: the lower line), and it
 *    must be listed by at least {@link MIN_BOOKS} bookmakers. A line only one
 *    book offers is usually an alternate, and an alternate set low would
 *    inflate the hit rate.
 * 3. The player must be on one of the game's two teams in the roster index,
 *    with at least {@link MIN_SAMPLE} published values in their last ten
 *    completed games.
 * 4. Hit rate = overs / published games in the L10 window; a push counts in
 *    the sample and not as an over.
 * 5. Rank by hit rate, then larger sample, then more bookmakers, then market
 *    order (PTS, REB, AST), then lower athlete id. One entry per player (their
 *    best market). Keep the top five.
 *
 * A hit rate here is a count of past games. It is not a probability.
 */

import { MARKET_PROP } from './courtgeekPlayerProps'
import type { RosterIndex } from './courtgeekRosterIndex'
import type { PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import { mostListedLine } from './keyPlayers'
import { hitRate, lastGames, PROPS, propValue, type HitRate, type PropKey } from './propObservation'

export const TRENDING_LIMIT = 5
export const TRENDING_WINDOW = 10
export const MIN_SAMPLE = 5
export const MIN_BOOKS = 2

export interface TrendingProp {
  athleteId: string
  name: string
  team: string
  gameId: string
  /** Tip-off; the client drops the entry once it passes. */
  commence: string
  prop: PropKey
  line: number
  books: number
  hit: HitRate
  /** L10 values, oldest first, for the mini chart (null = not published). */
  values: Array<number | null>
  dates: string[]
}

export interface TrendingProps {
  entries: TrendingProp[]
  /** Odds publication time for the slate's lines, or null when none matched. */
  oddsGeneratedAt: string | null
}

interface PropsFile {
  schema_version: number
  generated_at: string
  games: Array<{ game_id: string; commence_time: string; home: string; away: string }>
  players: Record<string, Array<{ game_id: string; market: string; line: number }>>
}

const ORDER = PROPS.map((p) => p.key)

export function selectTrendingProps(
  slate: ReadonlyArray<{ game_id: string; home: { abbreviation: string }; away: { abbreviation: string } }>,
  roster: RosterIndex | null,
  history: PlayerHistoryArtifact | null,
  raw: unknown,
  now: Date,
): TrendingProps {
  const file = raw as PropsFile | null
  if (!roster || !history || !file || file.schema_version !== 1 || !Array.isArray(file.games) || typeof file.players !== 'object') {
    return { entries: [], oddsGeneratedAt: null }
  }
  const slateTeams = new Map(slate.map((g) => [g.game_id, [g.home.abbreviation, g.away.abbreviation]]))
  const commence = new Map(file.games
    .filter((g) => slateTeams.has(g.game_id) && Date.parse(g.commence_time) > now.getTime())
    .map((g) => [g.game_id, g.commence_time]))
  const open = new Set(commence.keys())
  if (!open.size) return { entries: [], oddsGeneratedAt: null }
  const teamOf = new Map(roster.players.map((p) => [p.id, p]))

  const best = new Map<string, TrendingProp>()
  for (const [athleteId, rows] of Object.entries(file.players)) {
    const player = teamOf.get(athleteId)
    const games = history.players[`espn:${athleteId}`]?.observations ?? []
    if (!player || !games.length) continue
    const window = lastGames(games, TRENDING_WINDOW)
    for (const gameId of Array.from(open)) {
      if (!slateTeams.get(gameId)!.includes(player.team)) continue
      for (const prop of ORDER) {
        const lines = rows.filter((r) => r.game_id === gameId && MARKET_PROP[r.market] === prop && Number.isFinite(r.line)).map((r) => r.line)
        const main = mostListedLine(lines)
        if (!main || main.books < MIN_BOOKS) continue
        const values = window.map((o) => propValue(o, prop))
        const hit = hitRate(values, main.line)
        if (hit.sample < MIN_SAMPLE) continue
        const entry: TrendingProp = {
          athleteId, name: player.name, team: player.team, gameId, commence: commence.get(gameId)!, prop, line: main.line, books: main.books, hit,
          values, dates: window.map((o) => o.date_utc),
        }
        const current = best.get(athleteId)
        if (!current || rank(entry, current) < 0) best.set(athleteId, entry)
      }
    }
  }
  const entries = Array.from(best.values()).sort(rank).slice(0, TRENDING_LIMIT)
  return { entries, oddsGeneratedAt: entries.length ? file.generated_at : null }
}

function rank(a: TrendingProp, b: TrendingProp): number {
  return (b.hit.rate! - a.hit.rate!) || (b.hit.sample - a.hit.sample) || (b.books - a.books)
    || (ORDER.indexOf(a.prop) - ORDER.indexOf(b.prop)) || (Number(a.athleteId) - Number(b.athleteId))
}
