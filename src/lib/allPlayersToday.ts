/**
 * "All Players Today": every current-roster player on the displayed slate,
 * with each PTS/REB/AST line actually published for that game and how often
 * the player's completed games cleared it.
 *
 * **Rules (deterministic; no model):**
 *
 * - Players: roster-index players whose team is in a slate game. The game is
 *   matched by CourtGeek game id; odds for any other game are never read.
 * - Line: for each market, the line listed by the most bookmakers for this
 *   game (ties: the lower line), with that book count. A market nobody lists
 *   is `null`, never an estimate or an average of lines.
 * - Hit rates: L5 and L10 counts of overs and unders against that line, from
 *   completed games in the published player history. A push counts in the
 *   sample, not as an over or under. These are counts of past games, **not**
 *   probabilities, and none is produced without a published line.
 */

import { MARKET_PROP } from './courtgeekPlayerProps'
import type { PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import type { RosterIndex } from './courtgeekRosterIndex'
import { mostListedLine } from './keyPlayers'
import { hitRate, lastGames, PROPS, type HitRate, type PropKey } from './propObservation'

export const RECENT_WINDOW = 10

export interface SlatePropMarket {
  line: number | null
  books: number
  l5: HitRate | null
  l10: HitRate | null
  /** L10 values, oldest first; null = not published for that game. */
  values: Array<number | null>
}

export interface SlatePlayer {
  athleteId: string
  name: string
  team: string
  position: string | null
  opponent: string
  home: boolean
  gameId: string
  commence: string
  dates: string[]
  /** Completed games in the published history (any window). */
  gamesObserved: number
  markets: Record<PropKey, SlatePropMarket>
}

export interface AllPlayersToday {
  players: SlatePlayer[]
  games: Array<{ gameId: string; commence: string; home: string; away: string }>
  /** Odds publication time, or null when no line for this slate was found. */
  oddsGeneratedAt: string | null
  historyGeneratedAt: string | null
  rosterRetrievedAt: string | null
}

interface PropsFile {
  schema_version: number
  generated_at: string
  players: Record<string, Array<{ game_id: string; market: string; line: number }>>
}

type SlateGame = { game_id: string; date_utc: string; home: { abbreviation: string }; away: { abbreviation: string } }

export function selectAllPlayersToday(
  slate: ReadonlyArray<SlateGame>,
  roster: RosterIndex | null,
  history: PlayerHistoryArtifact | null,
  rawProps: unknown,
): AllPlayersToday {
  const games = slate.map((g) => ({ gameId: g.game_id, commence: g.date_utc, home: g.home.abbreviation, away: g.away.abbreviation }))
  const empty = { players: [], games, oddsGeneratedAt: null, historyGeneratedAt: history?.generated_at ?? null, rosterRetrievedAt: roster?.retrievedAt ?? null }
  if (!roster || !slate.length) return empty
  const props = rawProps as PropsFile | null
  const odds = props && props.schema_version === 1 && typeof props.players === 'object' ? props : null
  const gameOf = new Map<string, { game: (typeof games)[number]; home: boolean }>()
  for (const game of games) {
    gameOf.set(game.home, { game, home: true })
    gameOf.set(game.away, { game, home: false })
  }
  let anyLine = false
  const players = roster.players.flatMap((p): SlatePlayer[] => {
    const match = gameOf.get(p.team)
    if (!match) return []
    const observed = history?.players[`espn:${p.id}`]?.observations ?? []
    const window = lastGames(observed, RECENT_WINDOW)
    const rows = (odds?.players[p.id] ?? []).filter((r) => r.game_id === match.game.gameId && Number.isFinite(r.line))
    const markets = Object.fromEntries(PROPS.map(({ key }) => {
      const main = mostListedLine(rows.filter((r) => MARKET_PROP[r.market] === key).map((r) => r.line))
      const values = window.map((o) => o[key])
      if (main) anyLine = true
      return [key, {
        line: main?.line ?? null,
        books: main?.books ?? 0,
        l5: main ? hitRate(values.slice(-5), main.line) : null,
        l10: main ? hitRate(values, main.line) : null,
        values,
      }]
    })) as Record<PropKey, SlatePropMarket>
    return [{
      athleteId: p.id, name: p.name, team: p.team, position: p.position,
      opponent: match.home ? match.game.away : match.game.home, home: match.home,
      gameId: match.game.gameId, commence: match.game.commence,
      dates: window.map((o) => o.date_utc), gamesObserved: history?.players[`espn:${p.id}`]?.completed_observations ?? 0, markets,
    }]
  })
  players.sort((a, b) => Date.parse(a.commence) - Date.parse(b.commence) || a.gameId.localeCompare(b.gameId)
    || Number(b.markets.pts.line !== null) - Number(a.markets.pts.line !== null) || a.name.localeCompare(b.name))
  return { ...empty, players, oddsGeneratedAt: anyLine ? odds!.generated_at : null }
}
