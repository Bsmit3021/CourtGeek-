/** Observed, retrospective directional agreement; not a forecast or a return calculation. */
import type { PublicGame, Stat } from './betaForecastSchema'
import { easternDay } from './courtside'

export type PropPerformance = { day: string; stats: Record<Stat, { correct: number; incorrect: number }> }
export type ArchivedLine = { athlete_id: string; stat: Stat; book: string; line: number }
export type ArchivedGame = { game_id: string; captured_at: string; lines: ArchivedLine[] }
export type PropArchive = { day: string; games: ArchivedGame[] }
type Actual = { game_id: string; date_utc: string } & Record<Stat, number | null>
type Histories = Record<string, { observations: Actual[] }>
const stats = ['pts', 'reb', 'ast'] as const

export function previousEasternDay(now: number): string {
  const day = easternDay(new Date(now).toISOString())
  return new Date(Date.parse(day + 'T00:00:00Z') - 86_400_000).toISOString().slice(0, 10)
}

export function scorePropPerformance(day: string, archive: PropArchive | null, forecasts: Map<string, { game: PublicGame }>, histories: Histories): PropPerformance {
  const result: PropPerformance = { day, stats: { pts: { correct: 0, incorrect: 0 }, reb: { correct: 0, incorrect: 0 }, ast: { correct: 0, incorrect: 0 } } }
  if (!archive || archive.day !== day || !Array.isArray(archive.games)) return result
  const seen = new Set<string>()
  for (const entry of archive.games) {
    const game = forecasts.get(entry.game_id)?.game
    if (!game || seen.has(entry.game_id) || game.timing.mode !== 'pregame') continue
    const tip = Date.parse(game.tipoff_utc), captured = Date.parse(entry.captured_at)
    if (!Number.isFinite(tip) || !(captured < tip) || !(Date.parse(game.timing.issued_at_utc) < tip) || easternDay(game.tipoff_utc) !== day) continue
    seen.add(entry.game_id)
    const lines = new Map<string, Map<string, Set<number>>>()
    for (const row of entry.lines) {
      if (!stats.includes(row.stat) || !row.book || !Number.isFinite(row.line)) continue
      const key = row.athlete_id + ':' + row.stat
      const books = lines.get(key) ?? new Map<string, Set<number>>()
      const values = books.get(row.book) ?? new Set<number>()
      values.add(row.line); books.set(row.book, values); lines.set(key, books)
    }
    const players = new Set<string>()
    for (const p of game.players) {
      if (players.has(p.athlete_id)) continue
      players.add(p.athlete_id)
      const actual = histories['espn:' + p.athlete_id]?.observations.find(o => o.game_id === game.game_id && Number.isFinite(Date.parse(o.date_utc)) && easternDay(o.date_utc) === day)
      if (!actual) continue // Only completed, played observations enter the history artifact.
      for (const stat of stats) {
        const projected = p.stats[stat].value, observed = actual[stat]
        if (projected === null || observed === null || !Number.isFinite(projected) || !Number.isFinite(observed)) continue
        const books = lines.get(p.athlete_id + ':' + stat)
        if (!books) continue
        const values = [...books.values()].filter(v => v.size === 1).map(v => [...v][0]).sort((a, b) => a - b)
        if (!values.length) continue
        const middle = Math.floor(values.length / 2)
        const line = values.length % 2 ? values[middle] : (values[middle - 1] + values[middle]) / 2
        const prediction = Math.sign(projected - line), outcome = Math.sign(observed - line)
        if (!prediction || !outcome) continue // No direction / push.
        result.stats[stat][prediction === outcome ? 'correct' : 'incorrect']++
      }
    }
  }
  return result
}
