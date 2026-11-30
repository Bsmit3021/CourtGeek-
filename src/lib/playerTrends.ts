/**
 * Performance trends and consistency from published game history.
 *
 * **Descriptive statistics of games already played.** Nothing here predicts,
 * estimates a probability or scores a player.
 *
 * Input is one player's completed appearances, oldest first, as published:
 * one season, did-not-play games already excluded. For each of PTS, REB and AST:
 *
 * - The sample is the latest {@link TREND_MAX_GAMES} appearances.
 * - It needs at least {@link TREND_MIN_GAMES} appearances and a published value
 *   in every one of them. A gap is never skipped over or read as zero; the
 *   statistic is reported as having insufficient history.
 * - **Trend:** two equal, non-overlapping windows at the newest end, so 5 to 10
 *   games each. With an odd sample the oldest game is left out of the trend
 *   only. `change` is the recent average minus the previous average.
 * - **Classification**, on unrounded figures, needs both: `|change|` at or
 *   above the statistic's threshold, and at least
 *   {@link TREND_ERROR_MULTIPLE} times its estimated standard error,
 *   `sqrt((var(recent) + var(previous)) / k)` with sample variances (n − 1).
 *   Then improving or declining by sign; otherwise stable ("No Clear Trend").
 *   With no variation in either window the error is zero and the threshold
 *   alone decides. This filter is descriptive: it is not a significance test,
 *   chance still produces some labels, and no label predicts a game.
 *   See `docs/phase-11a-trend-evaluation.md`.
 * - **Consistency:** over the whole sample, including a game the trend leaves
 *   out. Median and quartiles interpolate linearly between ordered values
 *   (type 7, the spreadsheet and NumPy default). The standard deviation is the
 *   sample one (n − 1).
 */

export const TREND_STATS = ['pts', 'reb', 'ast'] as const
export type TrendStat = (typeof TREND_STATS)[number]

export const TREND_MAX_GAMES = 20
export const TREND_MIN_GAMES = 10
export const ROLLING_GAMES = 5
/** Change in the per-game average, window over window, that counts as movement. */
export const TREND_THRESHOLD: Record<TrendStat, number> = { pts: 2, reb: 1, ast: 1 }
/** A change must also be this many times its estimated standard error. */
export const TREND_ERROR_MULTIPLE = 2

/** What a label means, in one place for every surface that shows one. */
export const TREND_RULE_TEXT =
  `Trending up or down means the average moved by at least ${TREND_THRESHOLD.pts} points, ${TREND_THRESHOLD.reb} rebound or `
  + `${TREND_THRESHOLD.ast} assist per game, and by a large amount compared with how much those games varied. Anything else `
  + 'is No Clear Trend. These labels describe games already played. Some still happen by chance, and none predicts the next game.'

export type TrendClass = 'improving' | 'stable' | 'declining' | 'insufficient'

export type TrendGame = Record<TrendStat, number | null>

export interface Spread {
  sample: number
  average: number
  median: number
  min: number
  max: number
  /** Sample standard deviation (n − 1). */
  standardDeviation: number
  q1: number
  q3: number
  /** q3 − q1: the width of the middle half. */
  iqr: number
}

export type StatTrend =
  | {
    status: 'insufficient'
    reason: 'too_few_games' | 'missing_values'
    /** Appearances in the sample, and how many of them lack this statistic. */
    games: number
    missing: number
  }
  | {
    status: Exclude<TrendClass, 'insufficient'>
    /** Appearances in the sample. */
    games: number
    /** Games in each window. */
    window: number
    omittedOldest: boolean
    recentAverage: number
    previousAverage: number
    /** Recent minus previous, in points, rebounds or assists per game. */
    change: number
    /** The whole sample, oldest first. */
    values: number[]
    spread: Spread
    /** {@link ROLLING_GAMES}-game averages, each ending at one game, oldest first. */
    rolling: number[]
  }

const sum = (values: ReadonlyArray<number>) => values.reduce((total, value) => total + value, 0)

/** Linear interpolation between the ordered values at position (n − 1)·p. */
export function quantile(sorted: ReadonlyArray<number>, p: number): number {
  const at = (sorted.length - 1) * p
  const low = Math.floor(at)
  return sorted[low] + (at - low) * ((sorted[low + 1] ?? sorted[low]) - sorted[low])
}

export function spreadOf(values: ReadonlyArray<number>): Spread | null {
  if (values.length < 2) return null
  const sorted = [...values].sort((a, b) => a - b)
  const average = sum(values) / values.length
  const q1 = quantile(sorted, 0.25)
  const q3 = quantile(sorted, 0.75)
  return {
    sample: values.length,
    average,
    median: quantile(sorted, 0.5),
    min: sorted[0],
    max: sorted[sorted.length - 1],
    standardDeviation: Math.sqrt(sum(values.map((v) => (v - average) ** 2)) / (values.length - 1)),
    q1,
    q3,
    iqr: q3 - q1,
  }
}

/** The threshold half of the rule: which way, if the change is large enough to count. */
export function classifyChange(change: number, stat: TrendStat): Exclude<TrendClass, 'insufficient'> {
  const threshold = TREND_THRESHOLD[stat]
  return change >= threshold ? 'improving' : change <= -threshold ? 'declining' : 'stable'
}

/**
 * Whether the difference between two equal windows of k games is at least
 * {@link TREND_ERROR_MULTIPLE} standard errors. Squared and cross-multiplied,
 * `D²(k − 1) ≥ m²(qR + qP)`, where D is the difference of sums and
 * q = kΣx² − (Σx)². With whole-number statistics every term is exact, so a
 * change on the boundary is not lost to a square root, and no variation at all
 * needs no division by zero.
 */
export function clearsVariation(recent: ReadonlyArray<number>, previous: ReadonlyArray<number>): boolean {
  const k = recent.length
  if (k < 2 || previous.length !== k) return false
  // Never negative, even if rounding of fractional input would make it so.
  const q = (values: ReadonlyArray<number>) => Math.max(0, k * sum(values.map((v) => v * v)) - sum(values) ** 2)
  const difference = sum(recent) - sum(previous)
  return difference ** 2 * (k - 1) >= TREND_ERROR_MULTIPLE ** 2 * (q(recent) + q(previous))
}

export function rollingAverages(values: ReadonlyArray<number>, size = ROLLING_GAMES): number[] {
  return values.length < size ? []
    : Array.from({ length: values.length - size + 1 }, (_, i) => sum(values.slice(i, i + size)) / size)
}

/** `games` is one player's completed appearances, oldest first. */
export function analyzeStat(games: ReadonlyArray<TrendGame>, stat: TrendStat): StatTrend {
  const sample = games.slice(-TREND_MAX_GAMES)
  const raw = sample.map((game) => game[stat])
  const values = raw.filter((v): v is number => typeof v === 'number' && Number.isFinite(v))
  const missing = sample.length - values.length
  if (sample.length < TREND_MIN_GAMES) return { status: 'insufficient', reason: 'too_few_games', games: sample.length, missing }
  if (missing) return { status: 'insufficient', reason: 'missing_values', games: sample.length, missing }

  const window = Math.floor(values.length / 2)
  const latest = values.slice(-window)
  const before = values.slice(-2 * window, -window)
  const recent = sum(latest)
  const previous = sum(before)
  // One division of the difference of sums, so a change of exactly the
  // threshold is not lost to two rounded averages being subtracted.
  const change = (recent - previous) / window
  return {
    status: clearsVariation(latest, before) ? classifyChange(change, stat) : 'stable',
    games: values.length,
    window,
    omittedOldest: values.length % 2 === 1,
    recentAverage: recent / window,
    previousAverage: previous / window,
    change,
    values,
    spread: spreadOf(values)!,
    rolling: rollingAverages(values),
  }
}

export const analyzeHistory = (games: ReadonlyArray<TrendGame>): Record<TrendStat, StatTrend> =>
  Object.fromEntries(TREND_STATS.map((stat) => [stat, analyzeStat(games, stat)])) as Record<TrendStat, StatTrend>

/** `+3.2`, `−1.4`, `0.0`. A change that rounds to nothing carries no sign. */
export function signedChange(change: number): string {
  const text = Math.abs(change).toFixed(1)
  return Number(text) === 0 ? text : `${change > 0 ? '+' : '−'}${text}`
}

export const TREND_LABEL: Record<TrendClass, string> = {
  improving: 'Trending Up', stable: 'No Clear Trend', declining: 'Trending Down', insufficient: 'Insufficient history',
}
/** A shape beside every colour. */
export const TREND_SYMBOL: Record<TrendClass, string> = { improving: '▲', stable: '■', declining: '▼', insufficient: '–' }
/** Positive, stable and negative data accents; insufficient history stays grey. */
export const TREND_COLOR: Record<TrendClass, string> = {
  improving: 'var(--accent-primary)', stable: 'var(--accent-warn)', declining: 'var(--accent-loss)', insufficient: 'var(--text-tertiary)',
}
