import { act, renderHook } from '@testing-library/react'
import { useStandings } from '@/hooks/useStandings'

const T0 = Date.parse('2026-11-06T02:00:00Z')
const body = (at: number) => ({ status: 'ok', season: 2027, fetchedAt: new Date(at).toISOString(), providerTimestamp: new Date(at).toISOString(), teams: [] })
const answer = (at: number) => ({ ok: true, json: async () => body(at) })
const settle = (ms = 0) => act(async () => { await jest.advanceTimersByTimeAsync(ms) })

describe('useStandings', () => {
  const realFetch = global.fetch
  beforeEach(() => { jest.useFakeTimers().setSystemTime(T0) })
  afterEach(() => { global.fetch = realFetch; jest.useRealTimers() })

  test('an open page ages to stale with no further request', async () => {
    global.fetch = jest.fn().mockResolvedValue(answer(T0)) as any
    const { result } = renderHook(() => useStandings())
    await settle()
    expect(result.current.freshness).toBe('current')
    await settle(16 * 60_000)
    expect(result.current.freshness).toBe('stale')
    expect(global.fetch).toHaveBeenCalledTimes(1)
  })

  test('a stale first answer gets exactly one follow-up, which can recover', async () => {
    global.fetch = jest.fn().mockResolvedValueOnce(answer(T0 - 60 * 60_000)).mockResolvedValue(answer(T0)) as any
    const { result } = renderHook(() => useStandings())
    await settle()
    expect(result.current.freshness).toBe('stale')
    await settle(15_000)
    expect(result.current.freshness).toBe('current')
    await settle(60_000)
    expect(global.fetch).toHaveBeenCalledTimes(2)
  })

  test('a persistently stale answer does not poll', async () => {
    global.fetch = jest.fn().mockResolvedValue(answer(T0 - 60 * 60_000)) as any
    renderHook(() => useStandings())
    await settle(60 * 60_000)
    expect(global.fetch).toHaveBeenCalledTimes(2)
  })

  test('a failed re-read keeps the snapshot and its original timestamp', async () => {
    global.fetch = jest.fn().mockResolvedValueOnce(answer(T0)).mockRejectedValue(new Error('offline')) as any
    const { result } = renderHook(() => useStandings({ gamesUnderway: true }))
    await settle()
    await settle(5 * 60_000)
    expect(global.fetch).toHaveBeenCalledTimes(2)
    expect(result.current.snapshot?.fetchedAt).toBe(new Date(T0).toISOString())
  })

  test('no failure and no snapshot is unavailable', async () => {
    global.fetch = jest.fn().mockRejectedValue(new Error('offline')) as any
    const { result } = renderHook(() => useStandings())
    await settle()
    expect(result.current).toMatchObject({ freshness: 'unavailable', snapshot: null, loading: false })
  })
})
