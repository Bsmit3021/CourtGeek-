/** Synthetic games test the rules; they are never published coverage. */
import { PLAYER_HISTORY_MAX_WINDOW } from '@/lib/courtgeekPlayerHistory'
import {
  analyzeHistory, analyzeStat, classifyChange, clearsVariation, quantile, rollingAverages, signedChange, spreadOf,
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

test.each(TREND_STATS)('%s: with no variation, exactly the threshold moves and anything under it is stable', (stat) => {
  const t = TREND_THRESHOLD[stat]
  expect(classifyChange(t, stat)).toBe('improving')
  expect(classifyChange(-t, stat)).toBe('declining')
  expect(classifyChange(t - 1e-9, stat)).toBe('stable')
  expect(classifyChange(-t + 1e-9, stat)).toBe('stable')
  expect(classifyChange(0, stat)).toBe('stable')
  for (let k = 5; k <= 10; k += 1) {
    // Two flat windows: the standard error is zero, so the threshold alone decides.
    const up = step(3, 3 + t, k)
    expect(done(analyzeStat(games(up), stat))).toMatchObject({ status: 'improving', change: t })
    expect(done(analyzeStat(games(step(3 + t, 3, k)), stat))).toMatchObject({ status: 'declining', change: -t })
    // One total point short of it.
    const short = [...up.slice(0, -1), up[up.length - 1] - 1]
    expect(done(analyzeStat(games(short), stat)).status).toBe('stable')
  }
})

describe('a change must also be twice its standard error', () => {
  const flat = Array(5).fill(4)
  // Mean 12 against 4: change 8, standard error exactly 4.
  const boundary = [0, 6, 14, 18, 22]

  test.each(TREND_STATS)('%s: exactly twice moves, in either direction', (stat) => {
    expect(done(analyzeStat(games([...flat, ...boundary]), stat))).toMatchObject({ status: 'improving', change: 8 })
    expect(done(analyzeStat(games([...boundary, ...flat]), stat))).toMatchObject({ status: 'declining', change: -8 })
  })

  test.each(TREND_STATS)('%s: a larger but noisier change is no clear trend', (stat) => {
    const noisier = [0, 6, 14, 18, 23]
    expect(done(analyzeStat(games([...flat, ...noisier]), stat))).toMatchObject({ status: 'stable', change: 8.2 })
    expect(done(analyzeStat(games([...noisier, ...flat]), stat))).toMatchObject({ status: 'stable', change: -8.2 })
  })

  test('noise in the earlier window counts as much as noise in the later one', () => {
    expect(clearsVariation([20, 20, 20, 20, 20], [0, 30, 0, 30, 0])).toBe(false)
    expect(clearsVariation([20, 20, 20, 20, 20], [11, 13, 11, 13, 12])).toBe(true)
  })

  test('a low-variation change still has to reach the threshold', () => {
    expect(done(analyzeStat(games(step(10, 11)), 'pts'))).toMatchObject({ status: 'stable', change: 1 })
    expect(clearsVariation(Array(5).fill(11), Array(5).fill(10))).toBe(true)
  })

  test('no variation and no change is stable; unusable windows never qualify', () => {
    expect(done(analyzeStat(games(Array(20).fill(6)), 'pts'))).toMatchObject({ status: 'stable', change: 0 })
    expect(clearsVariation([1], [0])).toBe(false)
    expect(clearsVariation([], [])).toBe(false)
    expect(clearsVariation([5, 5, 5], [1, 1])).toBe(false)
  })

  test('fractional values never produce a negative spread or a missed flat window', () => {
    expect(clearsVariation(Array(7).fill(0.1 + 10), Array(7).fill(0.1))).toBe(true)
  })

  // The same rule written with variances and a square root, as the evaluation states it.
  test('matches the evaluated formula on many whole-number windows', () => {
    let seed = 7
    const next = () => (seed = (seed * 48271) % 2147483647)
    const variance = (v: number[]) => {
      const mean = v.reduce((a, b) => a + b, 0) / v.length
      return v.reduce((a, b) => a + (b - mean) ** 2, 0) / (v.length - 1)
    }
    for (let i = 0; i < 5000; i += 1) {
      const k = 5 + (next() % 6)
      const window = (base: number) => Array.from({ length: k }, () => base + (next() % 9))
      const recent = window(next() % 8), previous = window(next() % 8)
      const difference = (recent.reduce((a, b) => a + b, 0) - previous.reduce((a, b) => a + b, 0)) / k
      const error = Math.sqrt((variance(recent) + variance(previous)) / k)
      if (Math.abs(Math.abs(difference) - 2 * error) < 1e-9) continue
      expect(clearsVariation(recent, previous)).toBe(error === 0 || Math.abs(difference) >= 2 * error)
    }
  })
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
