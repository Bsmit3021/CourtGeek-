/** @jest-environment node */
import { MATCHUP_OPPONENTS } from '@/lib/matchupOpponents'
import { STANDINGS_REVALIDATE_SECONDS, STANDINGS_STALE_AFTER_MS, viewStandings, type StandingsSnapshot } from '@/lib/standings'

const EAST = new Set(['ATL','BKN','BOS','CHA','CHI','CLE','DET','IND','MIA','MIL','NY','ORL','PHI','TOR','WSH'])
const T0 = Date.parse('2026-11-06T02:00:00Z')
const MINUTE = 60_000

function feed(phxWins = 1, season = 2027) {
  const group = (abbreviation: string, east: boolean) => ({
    abbreviation,
    standings: { season, seasonType: 2, entries: MATCHUP_OPPONENTS.filter(t => EAST.has(t.abbreviation) === east).map((t, i) => {
      const wins = t.abbreviation === 'PHX' ? phxWins : 3
      return { team: { id: t.espnId, abbreviation: t.abbreviation }, stats: [
        { name: 'wins', value: wins }, { name: 'losses', value: 5 }, { name: 'playoffSeed', value: 15 - i },
      ] }
    }).reverse() },
  })
  return { season: { year: season }, children: [group('East', true), group('West', false)] }
}

/**
 * The documented ISR rule, as a test double: serve the stored copy, regenerate
 * past the window, store only a successful result. It exercises the real handler
 * in a fresh module each time, so nothing can survive in process memory. It does
 * not prove the platform follows the rule.
 */
function platform() {
  const store: { current: { body: any; at: number } | null } = { current: null }
  let upstream: () => Promise<Response>
  const calls = { count: 0 }
  const regenerate = async (now: number) => {
    jest.resetModules()
    global.fetch = jest.fn(() => { calls.count += 1; return upstream() }) as any
    jest.setSystemTime(now)
    const { GET } = await import('@/app/api/v1/standings/route')
    try {
      store.current = { body: await (await GET()).json(), at: now }
    } catch { /* failed regeneration: the stored copy stands */ }
  }
  return {
    calls,
    upstream: (fn: () => Promise<Response>) => { upstream = fn },
    request: async (now: number) => {
      if (!store.current) { await regenerate(now); const created = store.current as { body: any } | null; return created?.body ?? null }
      const { body: served, at } = store.current
      if (now - at >= STANDINGS_REVALIDATE_SECONDS * 1000) await regenerate(now)
      return served
    },
  }
}
const espn = (phxWins: number, date: number, season = 2027) => async () =>
  new Response(JSON.stringify(feed(phxWins, season)), { headers: { date: new Date(date).toUTCString() } })
const down = async () => { throw new Error('outage') }
const phx = (body: StandingsSnapshot) => body.teams.find(t => t.abbreviation === 'PHX')!

describe('standings route across refreshes', () => {
  const realFetch = global.fetch
  const phase = process.env.NEXT_PHASE
  beforeEach(() => { jest.useFakeTimers({ doNotFake: ['nextTick', 'setImmediate', 'queueMicrotask'] }); jest.spyOn(console, 'error').mockImplementation(() => {}) })
  afterEach(() => { global.fetch = realFetch; jest.useRealTimers(); jest.restoreAllMocks(); if (phase === undefined) delete process.env.NEXT_PHASE; else process.env.NEXT_PHASE = phase })

  test('valid start, cache hit, successful refresh', async () => {
    const p = platform()
    p.upstream(espn(1, T0))
    const first = await p.request(T0)
    expect(first).toMatchObject({ status: 'ok', fetchedAt: new Date(T0).toISOString() })
    expect(phx(first).wins).toBe(1)
    await p.request(T0 + MINUTE)
    expect(p.calls.count).toBe(1)
    p.upstream(espn(2, T0 + 5 * MINUTE))
    expect(phx(await p.request(T0 + 5 * MINUTE)).wins).toBe(1)
    expect(p.calls.count).toBe(2)
    expect(phx(await p.request(T0 + 6 * MINUTE)).wins).toBe(2)
  })

  test('failure after a valid response keeps its data and timestamps, each regeneration in a new module, then recovers', async () => {
    const p = platform()
    p.upstream(espn(1, T0))
    const good = await p.request(T0)
    p.upstream(down)
    for (const minutes of [5, 11, 17, 23]) expect(await p.request(T0 + minutes * MINUTE)).toEqual(good)
    expect(viewStandings(good, new Date(T0 + 23 * MINUTE)).freshness).toBe('stale')
    p.upstream(espn(2, T0 + 30 * MINUTE))
    await p.request(T0 + 30 * MINUTE)
    const recovered = await p.request(T0 + 31 * MINUTE)
    expect(phx(recovered).wins).toBe(2)
    expect(recovered.fetchedAt).toBe(new Date(T0 + 30 * MINUTE).toISOString())
    expect(viewStandings(recovered, new Date(T0 + 31 * MINUTE)).freshness).toBe('current')
  })

  test('a failure at runtime is thrown, never answered as cacheable data', async () => {
    jest.setSystemTime(T0)
    global.fetch = jest.fn(down) as any
    const { GET } = await import('@/app/api/v1/standings/route')
    await expect(GET()).rejects.toThrow('provider_failure')
  })

  test('with no earlier snapshot, runtime has nothing to serve and the build says unavailable with no timestamps', async () => {
    const p = platform()
    p.upstream(down)
    expect(await p.request(T0)).toBeNull()
    jest.resetModules()
    process.env.NEXT_PHASE = 'phase-production-build'
    global.fetch = jest.fn(down) as any
    const { GET } = await import('@/app/api/v1/standings/route')
    const response = await GET()
    expect(await response.json()).toEqual({ status: 'unavailable', reason: 'provider_failure' })
  })

  test('a timestamp ages to stale with no new fetch', async () => {
    const p = platform()
    p.upstream(espn(1, T0))
    const good = await p.request(T0)
    const calls = p.calls.count
    expect(viewStandings(good, new Date(T0 + STANDINGS_STALE_AFTER_MS)).freshness).toBe('current')
    expect(viewStandings(good, new Date(T0 + STANDINGS_STALE_AFTER_MS + 1)).freshness).toBe('stale')
    expect(p.calls.count).toBe(calls)
  })

  test('rollover: last season is refused by the route, and its retained copy is unavailable to readers', async () => {
    const july = Date.parse('2027-07-01T00:00:00Z')
    const p = platform()
    p.upstream(espn(1, T0))
    const old = await p.request(T0)
    p.upstream(espn(1, july, 2027))
    expect((await p.request(july)).season).toBe(2027)
    expect(await p.request(july + MINUTE)).toEqual(old)
    expect(viewStandings(old, new Date(july + MINUTE))).toEqual({ freshness: 'unavailable', snapshot: null })
  })

  test('official ranks survive the route', async () => {
    const p = platform()
    p.upstream(espn(1, T0))
    const { teams } = await p.request(T0)
    for (const conference of ['East', 'West']) {
      expect(teams.filter((t: any) => t.conference === conference).map((t: any) => t.conferenceRank)).toEqual(Array.from({ length: 15 }, (_, i) => i + 1))
    }
  })

  test('the segment window matches the shared constant', async () => {
    const route = await import('@/app/api/v1/standings/route')
    expect(route.revalidate).toBe(STANDINGS_REVALIDATE_SECONDS)
    expect(route.dynamic).toBe('force-static')
  })
})
