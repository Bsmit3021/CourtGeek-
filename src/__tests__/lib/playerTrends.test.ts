/** Synthetic games test the rules; they are never published coverage. */
import { PLAYER_HISTORY_MAX_WINDOW } from '@/lib/courtgeekPlayerHistory'
import {
  analyzeHistory, analyzeStat, classifyChange, quantile, rollingAverages, signedChange, spreadOf,
  TREND_MAX_GAMES, TREND_MIN_GAMES, TREND_STATS, TREND_THRESHOLD, type StatTrend, type TrendGame,
} from '@/lib/playerTrends'
import { TODAY_HISTORY_GAMES } from '@/lib/todayDashboard'

const games = (pts: Array<number | null>, reb: Array<number | null> = pts, ast: Array<number | null> = pts): TrendGame[] =>
  pts.map((value, i) => ({ pts: value, reb: reb[i], ast: ast[i] }))
/** A previous window of `k` games at `before`, then `k` at `after`. */
const step = (before: number, after: number, k = 5) => [...Array(k).fill(before), ...Array(k).fill(after)] as number[]
const done = (trend: StatTrend) => {
  if (trend.status === 'insufficient') throw new Error(`insufficient: ${trend.reason}`)
  return trend
}

test('the rules are the published ones', () => {
  expect(TREND_THRESHOLD).toEqual({ pts: 2, reb: 1, ast: 1 })
  expect([TREND_MIN_GAMES, TREND_MAX_GAMES]).toEqual([10, PLAYER_HISTORY_MAX_WINDOW])
  expect(TODAY_HISTORY_GAMES).toBe(PLAYER_HISTORY_MAX_WINDOW)
})

test('improving, declining and stable, with both window averages', () => {
  expect(done(analyzeStat(games(step(10, 16)), 'pts'))).toMatchObject({ status: 'improving', window: 5, previousAverage: 10, recentAverage: 16, change: 6, games: 10, omittedOldest: false })
  expect(done(analyzeStat(games(step(16, 10)), 'pts'))).toMatchObject({ status: 'declining', change: -6 })
  expect(done(analyzeStat(games(step(12, 13)), 'pts'))).toMatchObject({ status: 'stable', change: 1 })
})

test.each(TREND_STATS)('%s: exactly the threshold moves, anything under it is stable', (stat) => {
  const t = TREND_THRESHOLD[stat]
  expect(classifyChange(t, stat)).toBe('improving')
  expect(classifyChange(-t, stat)).toBe('declining')
  expect(classifyChange(t - 1e-9, stat)).toBe('stable')
  expect(classifyChange(-t + 1e-9, stat)).toBe('stable')
  expect(classifyChange(0, stat)).toBe('stable')
  for (let k = 5; k <= 10; k += 1) {
    // The whole recent window up by the threshold: exact, whatever the averages.
    const prior = Array.from({ length: k }, (_, i) => 3 + (i % 3))
    const up = [...prior, ...prior.map((v) => v + t)]
    expect(done(analyzeStat(games(up), stat))).toMatchObject({ status: 'improving', change: t })
    expect(done(analyzeStat(games([...up.slice(k), ...up.slice(0, k)]), stat))).toMatchObject({ status: 'declining', change: -t })
    // One total point short of it.
    const short = [...up.slice(0, -1), up[up.length - 1] - 1]
    expect(done(analyzeStat(games(short), stat)).status).toBe('stable')
  }
})

test('classification uses the unrounded change', () => {
  // 10 games a window, 19 more points in total: +1.9, which stays stable.
  const prior = Array(10).fill(10)
  const nearly = done(analyzeStat(games([...prior, ...Array(9).fill(12), 11]), 'pts'))
  expect(nearly.change).toBeCloseTo(1.9, 10)
  expect(nearly.status).toBe('stable')
  // 1.96 would print as +2.0 and is still under the threshold.
  expect(classifyChange(1.96, 'pts')).toBe('stable')
  expect(signedChange(1.96)).toBe('+2.0')
})

test('an odd sample leaves the oldest game out of the trend only', () => {
  const trend = done(analyzeStat(games([100, ...step(10, 11)]), 'pts'))
  expect(trend).toMatchObject({ games: 11, window: 5, omittedOldest: true, previousAverage: 10, recentAverage: 11, change: 1 })
  // Consistency still covers it.
  expect(trend.spread).toMatchObject({ sample: 11, max: 100 })
  expect(trend.values).toHaveLength(11)
})

test('only the latest twenty are used, giving ten-game windows', () => {
  const trend = done(analyzeStat(games([...Array(7).fill(90), ...step(5, 9, 10)]), 'pts'))
  expect(trend).toMatchObject({ games: 20, window: 10, previousAverage: 5, recentAverage: 9, omittedOldest: false })
  expect(trend.spread.max).toBe(9)
  expect(done(analyzeStat(games(Array(19).fill(4)), 'pts'))).toMatchObject({ window: 9, omittedOldest: true })
})

test.each([0, 1, 5, 9])('%i appearances is insufficient history', (count) => {
  expect(analyzeStat(games(Array(count).fill(8)), 'pts')).toEqual({ status: 'insufficient', reason: 'too_few_games', games: count, missing: 0 })
})

test('a missing value is never skipped or read as zero, and affects only its statistic', () => {
  const pts = [null, ...step(10, 20)]
  const history = analyzeHistory(games(pts, step(2, 2).concat(2), step(1, 4).concat(4)))
  // Even in the game the trend would have left out.
  expect(history.pts).toEqual({ status: 'insufficient', reason: 'missing_values', games: 11, missing: 1 })
  expect(history.reb.status).toBe('stable')
  expect(history.ast.status).toBe('improving')
  // A gap older than the twenty-game sample does not count.
  expect(analyzeStat(games([null, ...Array(20).fill(3)]), 'pts').status).toBe('stable')
})

test('zeros are real values', () => {
  expect(done(analyzeStat(games(step(2, 0)), 'pts'))).toMatchObject({ status: 'declining', recentAverage: 0, change: -2 })
  const none = done(analyzeStat(games(Array(10).fill(0)), 'ast'))
  expect(none).toMatchObject({ status: 'stable', change: 0, recentAverage: 0, previousAverage: 0 })
  expect(none.spread).toMatchObject({ median: 0, min: 0, max: 0, standardDeviation: 0, iqr: 0 })
})

test('constant values have no spread and a flat rolling line', () => {
  const trend = done(analyzeStat(games(Array(12).fill(7)), 'reb'))
  expect(trend.spread).toEqual({ sample: 12, average: 7, median: 7, min: 7, max: 7, standardDeviation: 0, q1: 7, q3: 7, iqr: 0 })
  expect(trend.rolling).toEqual(Array(8).fill(7))
  expect(signedChange(trend.change)).toBe('0.0')
})

test('median, quartiles, range and sample standard deviation', () => {
  const spread = spreadOf([10, 1, 9, 2, 8, 3, 7, 4, 6, 5])!
  expect(spread).toMatchObject({ sample: 10, average: 5.5, median: 5.5, min: 1, max: 10, q1: 3.25, q3: 7.75, iqr: 4.5 })
  expect(spread.standardDeviation).toBeCloseTo(Math.sqrt(82.5 / 9), 12)
  expect(spreadOf([2, 4, 4, 4, 5, 5, 7, 9])!.standardDeviation).toBeCloseTo(Math.sqrt(32 / 7), 12)
  expect(spreadOf([3, 1, 2])!.median).toBe(2)
  expect(quantile([5], 0.75)).toBe(5)
  expect(spreadOf([5])).toBeNull()
  expect(spreadOf([])).toBeNull()
})

test('rolling averages end at each game and need a full window', () => {
  expect(rollingAverages([1, 2, 3, 4, 5, 6])).toEqual([3, 4])
  expect(rollingAverages([1, 2, 3, 4])).toEqual([])
})

test('inputs are not mutated and changes are signed plainly', () => {
  const input = games(step(3, 9))
  const copy = JSON.stringify(input)
  analyzeHistory(input)
  expect(JSON.stringify(input)).toBe(copy)
  expect([signedChange(3.25), signedChange(-1.4), signedChange(-0.01), signedChange(0)]).toEqual(['+3.3', '−1.4', '0.0', '0.0'])
})
