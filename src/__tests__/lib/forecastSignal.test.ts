import {
  PASS_BAND, evaluateSignal, historyPhrase, instantMs, publishedAverage,
  type CalibratedProjection, type ProjectionLookup,
} from '@/lib/forecastSignal'
import type { SlatePlayer, SlatePropMarket } from '@/lib/allPlayersToday'

const market = (values: Array<number | null>, line: number | null = null, books = 0): SlatePropMarket =>
  ({ line, books, price: null, l5: null, l10: null, values })

const player = (pts: SlatePropMarket): SlatePlayer => ({
  athleteId: '1966', name: 'A Player', team: 'LAL', position: 'F', opponent: 'BOS',
  home: true, gameId: 'g1', commence: '2026-11-19T00:30:00Z', dates: [], gamesObserved: 10,
  markets: { pts, reb: market([]), ast: market([]) },
  prominence: { tier: 3, minutes: 34, production: 40, games: 10 },
} as unknown as SlatePlayer)

// Tip-off is 2026-11-19T00:30:00Z; the default issue time is two and a half
// hours before it, and training stops a day earlier.
const projection = (over: number, extra: Partial<CalibratedProjection> = {}): CalibratedProjection => ({
  athleteId: '1966', gameId: 'g1', stat: 'pts', threshold: 27.5, value: 29,
  probabilityOver: over, validated: true,
  issuedAtUtc: '2026-11-18T22:00:00Z', trainedThroughUtc: '2026-11-18T00:00:00Z',
  modelId: 'test-1', ...extra,
})
const lookup = (p: CalibratedProjection | null): ProjectionLookup => () => p

describe('a direction needs all three of line, projection and calibration', () => {
  test('no posted line: no call, and the reason says so', () => {
    const s = evaluateSignal(player(market([20, 30])), 'pts', lookup(projection(0.9)))
    expect(s.direction).toBe('unavailable')
    expect(s.reason).toBe('no_line')
    expect(s.probability).toBeNull()
  })

  test('a line but no published projection: no call', () => {
    const s = evaluateSignal(player(market([20, 30], 27.5, 6)), 'pts')
    expect(s.direction).toBe('unavailable')
    expect(s.reason).toBe('no_projection')
    // The threshold and the history still come through for the detail panel.
    expect(s.threshold).toBe(27.5)
    expect(s.history?.sample).toBe(2)
  })

  test('an unvalidated projection cannot carry a direction', () => {
    // This is today's real case: a number exists, the backend has not
    // validated it, so the UI must not turn it into an over or an under.
    const s = evaluateSignal(player(market([20, 30], 27.5, 6)), 'pts', lookup(projection(0.95, { validated: false })))
    expect(s.direction).toBe('unavailable')
    expect(s.reason).toBe('not_validated')
    expect(s.probability).toBeNull()
  })

  test.each([Number.NaN, -0.1, 1.1, undefined as unknown as number])(
    'a probability of %p is not a calibration', (bad) => {
      const s = evaluateSignal(player(market([20, 30], 27.5, 6)), 'pts', lookup(projection(bad)))
      expect(s.direction).toBe('unavailable')
      expect(s.reason).toBe('no_calibration')
    })
})

describe('a validated calibration produces a call', () => {
  test('high probability over', () => {
    const s = evaluateSignal(player(market([20, 30], 27.5, 6)), 'pts', lookup(projection(0.82)))
    expect(s.direction).toBe('over')
    expect(s.probability).toBeCloseTo(0.82)
    expect(s.threshold).toBe(27.5)
  })

  test('high probability under reports its own confidence, not the over', () => {
    const s = evaluateSignal(player(market([20, 30], 27.5, 6)), 'pts', lookup(projection(0.12)))
    expect(s.direction).toBe('under')
    expect(s.probability).toBeCloseTo(0.88)
  })

  test('a coin flip is an evaluated pass, not a missing value', () => {
    const s = evaluateSignal(player(market([20, 30], 27.5, 6)), 'pts', lookup(projection(0.52)))
    expect(s.direction).toBe('pass')
    expect(s.reason).toBeNull()
    expect(s.probability).toBeCloseTo(0.52)
  })

  test('the pass band is a boundary, not a suggestion', () => {
    const just = evaluateSignal(player(market([], 27.5, 6)), 'pts', lookup(projection(PASS_BAND)))
    const under = evaluateSignal(player(market([], 27.5, 6)), 'pts', lookup(projection(PASS_BAND - 0.001)))
    expect(just.direction).toBe('over')
    expect(under.direction).toBe('pass')
  })
})

describe('a hit rate is never turned into a probability', () => {
  test('ten straight overs still produce no call and no percentage', () => {
    const values = [40, 41, 42, 43, 44, 45, 46, 47, 48, 49]
    const s = evaluateSignal(player(market(values, 27.5, 6)), 'pts')
    expect(s.history?.over).toBe(10)
    expect(s.history?.rate).toBe(1)
    // The row has a perfect record and still cannot say "over".
    expect(s.direction).toBe('unavailable')
    expect(s.probability).toBeNull()
  })

  test('the history is phrased as a count of games', () => {
    expect(historyPhrase({ over: 8, under: 2, push: 0, sample: 10, missing: 0, rate: 0.8 }, 27.5))
      .toBe('8 of 10 cleared 27.5')
    expect(historyPhrase({ over: 0, under: 0, push: 0, sample: 0, missing: 3, rate: null }, 27.5)).toBeNull()
    expect(historyPhrase(null, 27.5)).toBeNull()
  })
})

describe('published values', () => {
  test('an unpublished game is skipped, never counted as zero', () => {
    expect(publishedAverage([20, null, 30])).toBe(25)
    expect(publishedAverage([null, null])).toBeNull()
    expect(publishedAverage([])).toBeNull()
  })

  test('a push counts in the sample but is not an over', () => {
    const s = evaluateSignal(player(market([27.5, 30], 27.5, 4)), 'pts')
    expect(s.history).toMatchObject({ over: 1, under: 0, push: 1, sample: 2 })
  })

  test('an unpublished game lowers the sample, not the rate', () => {
    const s = evaluateSignal(player(market([30, null, 10], 27.5, 4)), 'pts')
    expect(s.history).toMatchObject({ over: 1, under: 1, sample: 2, missing: 1 })
  })
})

/* ── WP-F.1: the projection must still apply to the row it is shown on ──── */

const priced = (values: Array<number | null>, line: number, books = 6, bookmaker = 'FanDuel') => {
  const m = market(values, line, books)
  return { ...m, price: { over: -110, under: -110, bookmaker, lastUpdate: null } } as SlatePropMarket
}

describe('threshold binding', () => {
  test('a matching threshold carries the call', () => {
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts', lookup(projection(0.82, { threshold: 27.5 })))
    expect(s.direction).toBe('over')
  })

  test.each([[28.5], [27.0], [26.5]])('a line that moved to %p withdraws the call', (line) => {
    // The model priced 27.5. It was never asked about this number, and the
    // probability is not transferable to it.
    const s = evaluateSignal(player(market([], line, 6)), 'pts', lookup(projection(0.95, { threshold: 27.5 })))
    expect(s.direction).toBe('unavailable')
    expect(s.reason).toBe('threshold_moved')
    expect(s.probability).toBeNull()
    // The row still shows the line it is actually displaying, not the stale one.
    expect(s.threshold).toBe(line)
  })

  test('the evaluated threshold is never silently recalculated', () => {
    const s = evaluateSignal(player(market([], 28.5, 6)), 'pts', lookup(projection(0.95, { threshold: 27.5 })))
    expect(s.threshold).toBe(28.5)
    expect(s.probability).toBeNull()
  })

  test('equal values written differently still match', () => {
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts', lookup(projection(0.82, { threshold: 27.50 })))
    expect(s.direction).toBe('over')
  })

  test('a non-finite threshold on the projection is incomplete metadata', () => {
    for (const bad of [Number.NaN, Infinity, undefined as unknown as number]) {
      const s = evaluateSignal(player(market([], 27.5, 6)), 'pts', lookup(projection(0.82, { threshold: bad })))
      expect(s.reason).toBe('invalid_metadata')
    }
  })
})

describe('provider identity', () => {
  test('a book-specific projection holds while that book is the one shown', () => {
    const s = evaluateSignal(player(priced([], 27.5)), 'pts',
      lookup(projection(0.82, { bookmaker: 'FanDuel' })))
    expect(s.direction).toBe('over')
  })

  test('case and padding do not make it a different book', () => {
    const s = evaluateSignal(player(priced([], 27.5)), 'pts',
      lookup(projection(0.82, { bookmaker: '  fanduel ' })))
    expect(s.direction).toBe('over')
  })

  test('a different book withdraws the call even at the same number', () => {
    const s = evaluateSignal(player(priced([], 27.5, 6, 'DraftKings')), 'pts',
      lookup(projection(0.82, { bookmaker: 'FanDuel' })))
    expect(s.reason).toBe('provider_mismatch')
    expect(s.probability).toBeNull()
  })

  test('a book-specific projection needs an attributed price to match against', () => {
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts',
      lookup(projection(0.82, { bookmaker: 'FanDuel' })))
    expect(s.reason).toBe('provider_mismatch')
  })

  test('a consensus projection names no book and is unaffected', () => {
    for (const bookmaker of [null, undefined]) {
      const s = evaluateSignal(player(priced([], 27.5)), 'pts', lookup(projection(0.82, { bookmaker })))
      expect(s.direction).toBe('over')
    }
  })
})

describe('timestamps must be real instants', () => {
  test.each([
    ['2026', 'a bare year'],
    ['Nov 18 2026', 'a prose date'],
    ['2026-11-18T22:00', 'no zone — means different things in different places'],
    ['', 'empty'],
    ['not a date', 'junk'],
  ])('%s is refused (%s)', (stamp) => {
    expect(instantMs(stamp)).toBeNull()
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts', lookup(projection(0.82, { issuedAtUtc: stamp })))
    expect(s.reason).toBe('invalid_metadata')
  })

  test.each(['2026-11-18T22:00:00Z', '2026-11-18T22:00:00.500Z', '2026-11-18T17:00:00-05:00'])(
    '%s is a real instant', (stamp) => {
      expect(instantMs(stamp)).not.toBeNull()
    })

  test('a malformed training cutoff is refused too', () => {
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts',
      lookup(projection(0.82, { trainedThroughUtc: 'yesterday' })))
    expect(s.reason).toBe('invalid_metadata')
  })

  test('a missing model id is incomplete metadata', () => {
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts', lookup(projection(0.82, { modelId: '' })))
    expect(s.reason).toBe('invalid_metadata')
  })
})

describe('training cutoff cannot be later than issuance', () => {
  test('a model that saw events after it was issued is refused', () => {
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts', lookup(projection(0.9, {
      issuedAtUtc: '2026-11-18T22:00:00Z', trainedThroughUtc: '2026-11-18T23:00:00Z',
    })))
    expect(s.reason).toBe('trained_after_issue')
    expect(s.probability).toBeNull()
  })

  test('training up to the issue moment is allowed', () => {
    const at = '2026-11-18T22:00:00Z'
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts',
      lookup(projection(0.9, { issuedAtUtc: at, trainedThroughUtc: at })))
    expect(s.direction).toBe('over')
  })

  test('the comparison is by instant, not by string', () => {
    // Same moment, different zone spellings: not a violation.
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts', lookup(projection(0.9, {
      issuedAtUtc: '2026-11-18T22:00:00Z', trainedThroughUtc: '2026-11-18T17:00:00-05:00',
    })))
    expect(s.direction).toBe('over')
  })
})

describe('issuance must precede tip-off', () => {
  // The fixture game commences 2026-11-19T00:30:00Z.
  test('a projection issued before tip-off stands', () => {
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts',
      lookup(projection(0.82, { issuedAtUtc: '2026-11-19T00:29:59Z' })))
    expect(s.direction).toBe('over')
  })

  test.each([
    ['2026-11-19T00:30:00Z', 'exactly at tip-off'],
    ['2026-11-19T01:00:00Z', 'after tip-off'],
  ])('%s is refused (%s)', (issuedAtUtc) => {
    const s = evaluateSignal(player(market([], 27.5, 6)), 'pts', lookup(projection(0.95, { issuedAtUtc })))
    expect(s.reason).toBe('issued_after_tipoff')
    expect(s.probability).toBeNull()
  })

  test('a game with no readable tip-off cannot prove the projection was pregame', () => {
    const noTip = { ...player(market([], 27.5, 6)), commence: '' } as SlatePlayer
    const s = evaluateSignal(noTip, 'pts', lookup(projection(0.9)))
    expect(s.reason).toBe('no_tipoff')
  })
})

describe('the unavailable states stay truthful', () => {
  test('every refusal keeps the evidence and drops only the call', () => {
    const values = [30, 28, null, 26]
    for (const bad of [
      { threshold: 28.5 }, { issuedAtUtc: '2026-11-19T02:00:00Z' },
      { trainedThroughUtc: '2026-11-19T00:00:00Z' }, { modelId: '' },
    ] as Array<Partial<CalibratedProjection>>) {
      const s = evaluateSignal(player(market(values, 27.5, 6)), 'pts', lookup(projection(0.95, bad)))
      expect(s.direction).toBe('unavailable')
      expect(s.probability).toBeNull()
      expect(s.reason).not.toBeNull()
      // The panel underneath still has everything it had before.
      expect(s.values).toEqual(values)
      expect(s.history?.sample).toBe(3)
      expect(s.threshold).toBe(27.5)
    }
  })
})
