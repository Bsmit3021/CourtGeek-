/**
 * Reading the published sportsbook player-prop file
 * (`backend/scripts/build_player_props.py`).
 *
 * Server-only: the file is read off disk and one player's rows are handed to
 * the page. Prices are shown exactly as published, paired by the publisher;
 * nothing here derives a probability, edge or recommendation.
 */

import fs from 'node:fs'
import path from 'node:path'
import type { PropKey } from './propObservation'

const FILE = path.join(process.cwd(), 'backend', 'data', 'courtgeek', 'player_props.json')
/** Older than this, the page labels every price as stale. */
export const STALE_AFTER_MS = 3 * 3_600_000

export const MARKET_PROP: Record<string, PropKey> = {
  player_points: 'pts', player_rebounds: 'reb', player_assists: 'ast',
}

export interface SportsbookLine {
  prop: PropKey
  bookmaker: string
  line: number
  over: number
  under: number
  lastUpdate: string | null
}

export type PlayerOdds =
  | { status: 'available'; gameId: string; matchup: string; commence: string; generatedAt: string; stale: boolean; lines: SportsbookLine[] }
  | { status: 'unavailable'; reason: 'not_published' | 'quota_exhausted' | 'no_upcoming_market'; generatedAt: string | null }

interface Artifact {
  schema_version: number
  generated_at: string
  status: string
  games: Array<{ game_id: string; commence_time: string; home: string; away: string }>
  players: Record<string, Array<{ game_id: string; market: string; bookmaker: string; line: number; over: number; under: number; last_update: string | null }>>
}

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

/** Pure, so every state is testable without the disk. */
export function selectPlayerOdds(raw: unknown, athleteId: string, now: Date): PlayerOdds {
  const file = raw as Artifact | null
  if (!file || file.schema_version !== 1 || !Array.isArray(file.games) || typeof file.players !== 'object') {
    return { status: 'unavailable', reason: 'not_published', generatedAt: null }
  }
  const rows = file.players[athleteId] ?? []
  // The player's soonest game that has not tipped off.
  const game = file.games
    .filter((g) => Date.parse(g.commence_time) > now.getTime() && rows.some((r) => r.game_id === g.game_id))
    .sort((a, b) => Date.parse(a.commence_time) - Date.parse(b.commence_time))[0]
  if (!game) {
    return { status: 'unavailable', reason: file.status === 'quota_exhausted' ? 'quota_exhausted' : 'no_upcoming_market', generatedAt: file.generated_at }
  }
  const lines = rows.flatMap((r): SportsbookLine[] => {
    const prop = MARKET_PROP[r.market]
    return r.game_id === game.game_id && prop && isNum(r.line) && isNum(r.over) && isNum(r.under)
      ? [{ prop, bookmaker: r.bookmaker, line: r.line, over: r.over, under: r.under, lastUpdate: r.last_update ?? null }]
      : []
  }).sort((a, b) => a.bookmaker.localeCompare(b.bookmaker) || a.line - b.line)
  return {
    status: 'available', gameId: game.game_id, matchup: `${game.away} @ ${game.home}`, commence: game.commence_time,
    generatedAt: file.generated_at, stale: now.getTime() - Date.parse(file.generated_at) > STALE_AFTER_MS, lines,
  }
}

/** The raw published file, or null when it is missing or unreadable. */
export function readPlayerPropsArtifact(): unknown {
  try {
    return JSON.parse(fs.readFileSync(FILE, 'utf8'))
  } catch {
    return null
  }
}

export function getPlayerOdds(athleteId: string, now = new Date()): PlayerOdds {
  return selectPlayerOdds(readPlayerPropsArtifact(), athleteId, now)
}
