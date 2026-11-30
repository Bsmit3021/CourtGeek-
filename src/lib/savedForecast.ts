/**
 * The player estimates that were saved before a game, for comparing with what
 * happened. Server-only.
 *
 * The publisher writes each game's estimates once, before tip-off, into a
 * gzipped snapshot that is never rewritten. A snapshot is used only when its
 * content still matches its own seal (and its file name), it passes the same
 * strict parse as the published view, and the game in it says it was issued
 * before the scheduled tip-off. Anything else is treated as no snapshot: an
 * estimate is never rebuilt after the fact.
 */

import { createHash } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { gunzipSync } from 'node:zlib'

import { parseBetaForecast } from './betaForecast'
import { PREGAME, type PublicGame } from './betaForecastSchema'
import { toPublicForecast } from './publicForecast'

export const SNAPSHOT_DIR = 'backend/data/courtgeek/forecast_lab/snapshots'

export interface SavedPlayerForecast {
  game: PublicGame
}

/** JSON text with the whitespace between tokens removed; literals are untouched. */
function compact(text: string): string {
  return text.replace(/("(?:[^"\\]|\\.)*")|\s+/g, (_, literal: string | undefined) => literal ?? '')
}

/**
 * The publisher's seal: SHA-256 of the document with sorted keys and no
 * whitespace, without the seal itself. The file is already written with sorted
 * keys, so compacting its text reproduces those bytes exactly, number
 * formatting included.
 */
export function sealMatches(text: string, seal: unknown): boolean {
  if (typeof seal !== 'string' || !/^[0-9a-f]{64}$/.test(seal)) return false
  const parts = compact(text).split(`"forecast_sha256":"${seal}"`)
  if (parts.length !== 2) return false
  const [before, after] = parts
  const body = after.startsWith(',') ? before + after.slice(1) : before.replace(/,$/, '') + after
  return createHash('sha256').update(body).digest('hex') === seal
}

/** Every game in every snapshot that verifies, keyed by game id. */
export function readSnapshots(directory: string): Map<string, SavedPlayerForecast> {
  const games = new Map<string, SavedPlayerForecast>()
  let files: string[]
  try {
    files = fs.readdirSync(directory).filter((name) => name.endsWith('.json.gz')).sort()
  } catch {
    return games
  }
  for (const name of files) {
    try {
      const text = gunzipSync(fs.readFileSync(path.join(directory, name))).toString('utf8')
      const parsed = parseBetaForecast(JSON.parse(text))
      if (!sealMatches(text, parsed.forecast_sha256) || !name.includes(parsed.forecast_sha256.slice(0, 12))) continue
      for (const game of toPublicForecast(parsed).games) {
        const issued = Date.parse(game.timing.issued_at_utc)
        // The first issuance stands; names sort by the time they were written.
        if (games.has(game.game_id) || game.timing.mode !== PREGAME || !(issued < Date.parse(game.tipoff_utc))) continue
        games.set(game.game_id, { game })
      }
    } catch {
      // An unreadable or refused snapshot contributes nothing.
    }
  }
  return games
}

let cache: Map<string, SavedPlayerForecast> | null = null

export function getSavedPlayerForecast(gameId: string, directory?: string): SavedPlayerForecast | null {
  if (directory) return readSnapshots(directory).get(gameId) ?? null
  cache ??= readSnapshots(path.join(process.cwd(), SNAPSHOT_DIR))
  return cache.get(gameId) ?? null
}
