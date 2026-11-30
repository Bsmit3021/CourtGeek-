import {
  dashboardDays,
  easternClock,
  featuredTotals,
  publishedLabel,
  recentAverage,
  recentSeries,
  slateDay,
  tipoffLabel,
  withRecentHistory,
} from '@/lib/todayDashboard'
import { easternDay } from '@/lib/courtside'
import type { SlatePlayer, SlatePropMarket } from '@/lib/allPlayersToday'

const market = (values: Array<number | null>, line: number | null = null, books = 0): SlatePropMarket =>
  ({ line, books, price: null, l5: null, l10: null, values })

describe('recentAverage', () => {
  test('averages only the games the history published', () => {
    // The nulls are games with no published value. Treating one as a zero
    // would invent a scoreless game and drag the average down.
    expect(recentAverage([20, null, 30, null])).toEqual({ mean: 25, sample: 2, missing: 2 })
  })

  test('a genuine zero counts, unlike a missing value', () => {
    expect(recentAverage([0, 10]).mean).toBe(5)
    expect(recentAverage([null, 10]).mean).toBe(10)
  })

  test('no published value yields null, never zero', () => {
    expect(recentAverage([null, null])).toEqual({ mean: null, sample: 0, missing: 2 })
    expect(recentAverage([])).toEqual({ mean: null, sample: 0, missing: 0 })
  })

  test('a non-finite value is not published data', () => {
    expect(recentAverage([Number.NaN as unknown as number, 8]).mean).toBe(8)
  })
})

describe('recentSeries', () => {
  test('carries the peak for the chart’s one direct label', () => {
    expect(recentSeries(market([12, 31, null, 8])).peak).toBe(31)
  })

  test('a series with nothing published has no peak and no average', () => {
    const series = recentSeries(market([null, null]))
    expect(series.peak).toBeNull()
    expect(series.mean).toBeNull()
    expect(series.missing).toBe(2)
  })

  test('the line is passed through untouched and never inferred', () => {
    expect(recentSeries(market([20, 20], 24.5, 6)).line).toBe(24.5)
    // No book posted one: the chart says so rather than using the average.
    expect(recentSeries(market([20, 20])).line).toBeNull()
  })
})

describe('featuredTotals', () => {
  const player = {
    athleteId: '1', name: 'A Player', team: 'ATL', position: 'G', opponent: 'BOS',
    home: true, gameId: 'g1', commence: '2026-11-18T00:00:00Z', dates: [], gamesObserved: 3,
    markets: { pts: market([20, 30]), reb: market([5, null]), ast: market([]) },
    prominence: { tier: 3, minutes: 33.5, production: 40, games: 2 },
  } as unknown as SlatePlayer

  test('reads each market separately and keeps minutes from prominence', () => {
    const totals = featuredTotals(player)
    expect(totals.pts.mean).toBe(25)
    expect(totals.reb.mean).toBe(5)
    expect(totals.ast.mean).toBeNull()
    expect(totals.minutes).toBe(33.5)
    expect(totals.games).toBe(2)
  })
})

describe('dashboardDays', () => {
  test('groups tip-offs by their Eastern day and counts the games', () => {
    // 00:30 UTC on the 19th is still the evening of the 18th in New York,
    // which is the day the slate belongs to.
    const days = dashboardDays([
      { commence: '2026-11-19T00:30:00Z' },
      { commence: '2026-11-19T01:00:00Z' },
      { commence: '2026-11-20T03:00:00Z' },
    ])
    expect(days.map((d) => [d.day, d.games])).toEqual([['2026-11-18', 2], ['2026-11-19', 1]])
  })

  test('labels the day without slipping either side of midnight', () => {
    const [day] = dashboardDays([{ commence: '2026-11-19T00:30:00Z' }])
    expect(day.dayOfMonth).toBe('18')
    expect(day.weekday).toBe('Wed')
  })

  test('an unreadable tip-off is skipped rather than dated', () => {
    expect(dashboardDays([{ commence: 'not a date' }])).toEqual([])
  })
})

describe('tipoffLabel', () => {
  test('renders the Eastern clock time', () => {
    expect(tipoffLabel('2026-11-19T00:30:00Z')).toBe('7:30 PM ET')
  })

  test('an unreadable value returns null instead of a guess', () => {
    expect(tipoffLabel('')).toBeNull()
  })
})

describe('Eastern timestamps are deterministic across ICU builds', () => {
  // The hydration bug: `toLocaleString` asks CLDR to join the fields, and
  // CLDR 42 (ICU 72) changed the en-US date–time connector from ", " to
  // " at " and the space before AM/PM from U+0020 to U+202F. A page rendered
  // by one ICU and hydrated by another then disagrees with itself. These
  // formatters take only typed field values and supply every separator, so
  // there is no CLDR punctuation left to differ.

  test('the reported case renders the server form, not the " at " form', () => {
    expect(publishedLabel('2026-11-11T17:27:00Z')).toBe('Nov 11, 12:27 PM ET')
  })

  test.each([
    ['publishedLabel', (iso: string) => publishedLabel(iso)],
    ['tipoffLabel', (iso: string) => tipoffLabel(iso)],
  ])('%s emits no CLDR connector text', (_name, format) => {
    const out = format('2026-11-11T17:27:00Z')!
    // The two characters the ICU change introduces, and the word form.
    expect(out).not.toContain('\u202f')  // narrow no-break space
    expect(out).not.toContain('\u00a0')  // no-break space
    expect(out).not.toMatch(/ at /)
    // Nothing outside the set this module writes itself.
    expect(out).toMatch(/^(?:[A-Z][a-z]{2} \d{1,2}, )?\d{1,2}:\d{2} (?:AM|PM) ET$/)
    expect([...out].every((c) => c.codePointAt(0)! < 128)).toBe(true)
  })

  test('the same instant formats identically however it is reached', () => {
    // Two renders of one timestamp — which is what server and client each do —
    // must produce the same bytes.
    const iso = '2026-11-11T17:27:00Z'
    expect(publishedLabel(iso)).toBe(publishedLabel(new Date(iso).toISOString()))
    expect(publishedLabel(iso)).toBe(publishedLabel(iso))
    expect(tipoffLabel(iso)).toBe(tipoffLabel(iso))
  })

  test.each([
    // Spring forward: 02:00 does not exist, so 06:59Z is still EST and one
    // minute later is 03:00 EDT.
    ['2026-03-08T06:59:00Z', 'Mar 8, 1:59 AM ET'],
    ['2026-03-08T07:00:00Z', 'Mar 8, 3:00 AM ET'],
    // Fall back: 01:00 happens twice, in EDT then EST. Both are "1:00 AM",
    // which is correct — the label names the local clock, not the offset.
    ['2026-11-01T05:00:00Z', 'Nov 1, 1:00 AM ET'],
    ['2026-11-01T06:00:00Z', 'Nov 1, 1:00 AM ET'],
    // Either side of the DST window, and both ends of the 12-hour clock.
    ['2026-07-04T16:00:00Z', 'Jul 4, 12:00 PM ET'],
    ['2026-01-01T05:00:00Z', 'Jan 1, 12:00 AM ET'],
  ])('%s renders %s across daylight saving', (iso, expected) => {
    expect(publishedLabel(iso)).toBe(expected)
  })

  test('midnight is 12 AM on the 12-hour clock and 00 on the 24-hour one', () => {
    // `hour12: false` yields "24" on some ICU builds; h23 is pinned.
    expect(tipoffLabel('2026-01-01T05:00:00Z')).toBe('12:00 AM ET')
    expect(easternClock(new Date('2026-01-01T05:00:00Z'))).toBe('00:00')
    expect(easternClock(new Date('2026-01-01T17:00:00Z'))).toBe('12:00')
  })

  test('an unreadable timestamp is null, never a partial or "Invalid Date"', () => {
    for (const bad of ['', 'not a date', 'undefined']) {
      expect(publishedLabel(bad)).toBeNull()
      expect(tipoffLabel(bad)).toBeNull()
    }
    expect(easternClock(new Date('nonsense'))).toBeNull()
  })

  test('slateDay agrees with the rest of the app and guards bad input', () => {
    // The dashboard must not invent its own idea of which day a game is on.
    expect(slateDay('2026-11-19T00:30:00Z')).toBe(easternDay('2026-11-19T00:30:00Z'))
    expect(slateDay('2026-11-19T00:30:00Z')).toBe('2026-11-18')
    expect(slateDay('not a date')).toBeNull()
  })
})

describe('the twenty-appearance Today window', () => {
  const market = { line: 20.5, books: 2, price: null, l5: null, l10: null, values: [1, 2] }
  const slatePlayer = { athleteId: '1', markets: { pts: market, reb: market, ast: market }, dates: [],
    prominence: { tier: 3, minutes: 30, production: 25, games: 10 } } as never

  test('takes up to twenty published appearances and keeps the order inputs and lines', () => {
    const observations = Array.from({ length: 22 }, (_, i) => ({ pts: i, reb: null, ast: 0, minutes: i, date_utc: `d${i}` }))
    const player = withRecentHistory(slatePlayer, { players: { 'espn:1': { observations } } } as never)
    expect(player.markets.pts.values).toEqual(Array.from({ length: 20 }, (_, i) => i + 2))
    expect(player.markets.reb.values.every((v) => v === null)).toBe(true)
    expect(player.markets.ast.values.every((v) => v === 0)).toBe(true)
    expect(player.markets.pts).toMatchObject({ line: 20.5, books: 2 })
    expect(player.prominence).toMatchObject({ tier: 3, production: 25, games: 20, minutes: 11.5 })
  })

  test('no history stays empty, never padded', () => {
    const player = withRecentHistory(slatePlayer, null)
    expect(player.markets.pts.values).toEqual([])
    expect(player.prominence).toMatchObject({ games: 0, minutes: null })
  })
})
