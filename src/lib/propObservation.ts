/**
 * Player prop observations: counts over completed, published games only.
 *
 * Nothing here predicts, prices or grades. A "line" is the reader's own
 * threshold until verified sportsbook lines are integrated. `null` (a stat the
 * source did not publish) is excluded from every count and average; `0` is a
 * genuine zero and counts. DNPs never reach this module: the publisher
 * excludes them from observations and reports only their number.
 */

export type PropKey = 'pts' | 'reb' | 'ast'

export const PROPS: ReadonlyArray<{ key: PropKey; label: string; name: string }> = [
  { key: 'pts', label: 'PTS', name: 'Points' },
  { key: 'reb', label: 'REB', name: 'Rebounds' },
  { key: 'ast', label: 'AST', name: 'Assists' },
]

export interface PropGame {
  gameId: string
  dateUtc: string
  opponent: string | null
  home?: boolean | null
  minutes: number | null
  pts: number | null
  reb: number | null
  ast: number | null
}

/** One game's value for a prop; null when the source lacks any part of it. */
export function propValue(game: Pick<PropGame, 'pts' | 'reb' | 'ast'>, key: PropKey): number | null {
  return game[key]
}

export type PropResult = 'over' | 'under' | 'push' | 'missing'

/** One game against a line. An exact match is a push, never an over. */
export function propResult(value: number | null, line: number): PropResult {
  return value === null ? 'missing' : value > line ? 'over' : value < line ? 'under' : 'push'
}

/** Bar colour per result, shared by every prop chart. */
export const RESULT_FILL: Record<PropResult, string> = {
  over: 'var(--accent-primary)', under: 'var(--accent-loss)', push: 'var(--text-tertiary)', missing: 'var(--text-tertiary)',
}

export interface HitRate {
  over: number
  under: number
  push: number
  /** Games with a published value — the denominator. */
  sample: number
  /** Games in the window whose value was not published. */
  missing: number
  /** over / (over + under + push); null with no sample. */
  rate: number | null
}

export function hitRate(values: Array<number | null>, line: number): HitRate {
  let over = 0, under = 0, push = 0, missing = 0
  for (const value of values) {
    if (value === null) missing += 1
    else if (value > line) over += 1
    else if (value < line) under += 1
    else push += 1
  }
  const sample = over + under + push
  return { over, under, push, sample, missing, rate: sample ? over / sample : null }
}

/** Mean of published values only; null when none. */
export function average(values: Array<number | null>): number | null {
  const known = values.filter((v): v is number => v !== null)
  return known.length ? known.reduce((a, b) => a + b, 0) / known.length : null
}

/** The most recent `size` games (oldest-first input). */
export function lastGames<T>(games: T[], size: number): T[] {
  return games.slice(-size)
}

export interface Summary {
  average: number | null
  highest: number | null
  lowest: number | null
  /** Games with a published value; the rest are left out, never read as zero. */
  sample: number
  missing: number
}

export function summarize(values: Array<number | null>): Summary {
  const known = values.filter((v): v is number => v !== null)
  return {
    average: average(known),
    highest: known.length ? Math.max(...known) : null,
    lowest: known.length ? Math.min(...known) : null,
    sample: known.length,
    missing: values.length - known.length,
  }
}

/** A starting threshold: the average of the games shown, to the nearest half. */
export function defaultLine(values: Array<number | null>): number {
  const mean = average(values)
  return mean === null ? 0.5 : Math.max(0.5, Math.round(mean * 2) / 2)
}
