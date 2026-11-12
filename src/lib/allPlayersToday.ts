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
 * - Price: one attributed Over/Under pair per market, from a book listing the
 *   consensus line: the most recently updated one (ties: bookmaker name).
 *   Every other book stays on the player profile.
 * - Order: prominence from published box scores only (no odds, no model).
 *   Over the last ten completed games: rotation tier by average minutes
 *   (24+, 12+, under 12, no games), then average PTS+REB+AST, then average
 *   minutes, then name. Every rostered player of every slate team is kept.
 * - Missing lines carry a per-game reason that the file itself supports.
 */

import { MARKET_PROP } from './courtgeekPlayerProps'
import type { PlayerHistoryArtifact } from './courtgeekPlayerHistory'
import type { RosterIndex } from './courtgeekRosterIndex'
import { mostListedLine } from './keyPlayers'
import { hitRate, lastGames, PROPS, type HitRate, type PropKey } from './propObservation'

export const RECENT_WINDOW = 10

export interface SlatePrice {
  over: number
  under: number
  bookmaker: string
  lastUpdate: string | null
}

export interface SlatePropMarket {
  line: number | null
  books: number
  /** One attributed price at `line`; null when no book pairs one. */
  price: SlatePrice | null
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
  prominence: Prominence
}

export interface Prominence {
  /** 3 = 24+ min, 2 = 12+, 1 = under 12, 0 = no completed games. */
  tier: 0 | 1 | 2 | 3
  minutes: number | null
  production: number | null
  games: number
}

/**
 * Why a slate game has no lines. `tipped_before_fetch`: the props file was
 * produced after tip-off, when books no longer list the game.
 */
export type GameLines = 'published' | 'not_posted' | 'tipped_before_fetch' | 'no_file'

export interface AllPlayersToday {
  players: SlatePlayer[]
  games: Array<{ gameId: string; commence: string; home: string; away: string; lines: GameLines }>
  /** Odds publication time, or null when no line for this slate was found. */
  oddsGeneratedAt: string | null
  historyGeneratedAt: string | null
  rosterRetrievedAt: string | null
}

interface PropsFile {
  schema_version: number
  generated_at: string
  games?: Array<{ game_id: string }>
  players: Record<string, Array<{ game_id: string; market: string; line: number; bookmaker?: string; over?: number; under?: number; last_update?: string | null }>>
}

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)
const mean = (xs: number[]) => xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null

type Observation = { minutes?: number | null; pts: number | null; reb: number | null; ast: number | null }

export function prominence(observed: ReadonlyArray<Observation>): Prominence {
  const window = lastGames([...observed], RECENT_WINDOW)
  const minutes = mean(window.map((o) => o.minutes).filter(isNum))
  const production = mean(window.flatMap((o) => isNum(o.pts) && isNum(o.reb) && isNum(o.ast) ? [o.pts + o.reb + o.ast] : []))
  const tier = !window.length ? 0 : minutes === null ? 1 : minutes >= 24 ? 3 : minutes >= 12 ? 2 : 1
  return { tier, minutes, production, games: window.length }
}

export function byProminence(a: SlatePlayer, b: SlatePlayer): number {
  const x = a.prominence, y = b.prominence
  return y.tier - x.tier || (y.production ?? -1) - (x.production ?? -1) || (y.minutes ?? -1) - (x.minutes ?? -1)
    || a.name.localeCompare(b.name) || a.athleteId.localeCompare(b.athleteId)
}

/** The most recently updated book at the line (ties: bookmaker name). */
function priceAt(rows: PropsFile['players'][string], line: number): SlatePrice | null {
  const best = rows.filter((r) => r.line === line && isNum(r.over) && isNum(r.under) && r.bookmaker)
    .sort((a, b) => (Date.parse(b.last_update ?? '') || 0) - (Date.parse(a.last_update ?? '') || 0) || a.bookmaker!.localeCompare(b.bookmaker!))[0]
  return best ? { over: best.over!, under: best.under!, bookmaker: best.bookmaker!, lastUpdate: best.last_update ?? null } : null
}

type SlateGame = { game_id: string; date_utc: string; home: { abbreviation: string }; away: { abbreviation: string } }

export function selectAllPlayersToday(
  slate: ReadonlyArray<SlateGame>,
  roster: RosterIndex | null,
  history: PlayerHistoryArtifact | null,
  rawProps: unknown,
): AllPlayersToday {
  const props = rawProps as PropsFile | null
  const odds = props && props.schema_version === 1 && typeof props.players === 'object' && props.players ? props : null
  const lined = new Set<string>()
  for (const rows of Object.values(odds?.players ?? {})) for (const r of rows) lined.add(r.game_id)
  const linesFor = (g: SlateGame): GameLines => !odds ? 'no_file'
    : lined.has(g.game_id) ? 'published'
    : Date.parse(g.date_utc) <= Date.parse(odds.generated_at) ? 'tipped_before_fetch' : 'not_posted'
  const games = slate.map((g) => ({ gameId: g.game_id, commence: g.date_utc, home: g.home.abbreviation, away: g.away.abbreviation, lines: linesFor(g) }))
  const empty = { players: [], games, oddsGeneratedAt: null, historyGeneratedAt: history?.generated_at ?? null, rosterRetrievedAt: roster?.retrievedAt ?? null }
  if (!roster || !slate.length) return empty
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
      const marketRows = rows.filter((r) => MARKET_PROP[r.market] === key)
      const main = mostListedLine(marketRows.map((r) => r.line))
      const values = window.map((o) => o[key])
      if (main) anyLine = true
      return [key, {
        line: main?.line ?? null,
        books: main?.books ?? 0,
        price: main ? priceAt(marketRows, main.line) : null,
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
      prominence: prominence(observed),
    }]
  })
  players.sort(byProminence)
  return { ...empty, players, oddsGeneratedAt: anyLine ? odds!.generated_at : null }
}
