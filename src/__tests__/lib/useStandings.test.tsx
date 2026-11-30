import { act, renderHook } from '@testing-library/react'
import { useStandings } from '@/hooks/useStandings'
import { STANDINGS_TIMEOUT_MS } from '@/lib/standings'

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
    const { result } = renderHook(() => useStandings({ refreshWhileVisible: true }))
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

  describe('a request that hangs', () => {
    /** Answers only when the caller gives up, as a real fetch does. */
    const hang = () => jest.fn((_url: string, init: RequestInit) => new Promise((_resolve, reject) => {
      init.signal!.addEventListener('abort', () => reject(new Error('aborted')))
    }))

    test('is given up after the timeout and reported as failed, not left loading', async () => {
      global.fetch = hang() as any
      const { result } = renderHook(() => useStandings())
      await settle(STANDINGS_TIMEOUT_MS - 1)
      expect(result.current).toMatchObject({ loading: true, failed: false })
      await settle(1)
      expect(result.current).toMatchObject({ loading: false, failed: true, snapshot: null, freshness: 'unavailable' })
      expect(global.fetch).toHaveBeenCalledTimes(1)
    })

    test('retry reads again at once, never twice at a time, and recovers', async () => {
      global.fetch = hang() as any
      const { result } = renderHook(() => useStandings({ refreshWhileVisible: true }))
      await settle(STANDINGS_TIMEOUT_MS)
      await act(async () => { result.current.retry(); result.current.retry() })
      expect(global.fetch).toHaveBeenCalledTimes(2)
      expect(result.current).toMatchObject({ loading: true, failed: true })
      await settle(STANDINGS_TIMEOUT_MS)
      expect(result.current).toMatchObject({ loading: false, failed: true })
      global.fetch = jest.fn(async () => answer(Date.now())) as any
      await act(async () => { result.current.retry() })
      await settle()
      expect(result.current).toMatchObject({ loading: false, failed: false, freshness: 'current' })
    })

    test('during a refresh keeps the record already shown and says the refresh failed', async () => {
      global.fetch = jest.fn().mockResolvedValueOnce(answer(T0)).mockImplementation(hang()) as any
      const { result } = renderHook(() => useStandings({ refreshWhileVisible: true }))
      await settle()
      await settle(5 * 60_000 + STANDINGS_TIMEOUT_MS)
      expect(result.current).toMatchObject({ failed: true, snapshot: { fetchedAt: new Date(T0).toISOString() } })
    })

    test('is abandoned when the page is left', async () => {
      const fetcher = hang()
      global.fetch = fetcher as any
      const { unmount } = renderHook(() => useStandings())
      unmount()
      expect(fetcher.mock.calls[0][1].signal!.aborted).toBe(true)
      await settle(STANDINGS_TIMEOUT_MS)
      expect(fetcher).toHaveBeenCalledTimes(1)
    })
  })

  describe('refreshWhileVisible', () => {
    const FIVE = 5 * 60_000
    let state: DocumentVisibilityState
    const setVisibility = (next: DocumentVisibilityState) => act(async () => {
      state = next
      document.dispatchEvent(new Event('visibilitychange'))
      await jest.advanceTimersByTimeAsync(0)
    })
    const live = () => { global.fetch = jest.fn(async () => answer(Date.now())) as any }
    beforeEach(() => {
      state = 'visible'
      jest.spyOn(document, 'visibilityState', 'get').mockImplementation(() => state)
    })
    afterEach(() => jest.restoreAllMocks())

    test('reads once at start, again at five minutes, never early or twice', async () => {
      live()
      const { result } = renderHook(() => useStandings({ refreshWhileVisible: true }))
      await settle()
      expect(global.fetch).toHaveBeenCalledTimes(1)
      await settle(FIVE - 1)
      expect(global.fetch).toHaveBeenCalledTimes(1)
      await settle(1)
      expect(global.fetch).toHaveBeenCalledTimes(2)
      expect(result.current.snapshot?.fetchedAt).toBe(new Date(T0 + FIVE).toISOString())
      await settle(FIVE)
      expect(global.fetch).toHaveBeenCalledTimes(3)
      expect(global.fetch).toHaveBeenCalledWith('/api/v1/standings', expect.anything())
    })
    test('makes no request while hidden, catches up once on return, then resumes its interval', async () => {
      live()
      renderHook(() => useStandings({ refreshWhileVisible: true }))
      await settle()
      await setVisibility('hidden')
      await settle(30 * 60_000)
      expect(global.fetch).toHaveBeenCalledTimes(1)
      await setVisibility('visible')
      expect(global.fetch).toHaveBeenCalledTimes(2)
      await settle(FIVE - 1)
      expect(global.fetch).toHaveBeenCalledTimes(2)
      await settle(1)
      expect(global.fetch).toHaveBeenCalledTimes(3)
    })
    test('returning before it is due waits out the remainder, and flipping tabs adds no requests', async () => {
      live()
      renderHook(() => useStandings({ refreshWhileVisible: true }))
      await settle()
      await setVisibility('hidden')
      await settle(60_000)
      await setVisibility('visible')
      await setVisibility('hidden')
      await setVisibility('visible')
      expect(global.fetch).toHaveBeenCalledTimes(1)
      await settle(4 * 60_000)
      expect(global.fetch).toHaveBeenCalledTimes(2)
    })
    test('a tab opened hidden waits until first shown', async () => {
      state = 'hidden'
      live()
      const { result } = renderHook(() => useStandings({ refreshWhileVisible: true }))
      await settle(FIVE)
      expect(global.fetch).not.toHaveBeenCalled()
      await setVisibility('visible')
      expect(global.fetch).toHaveBeenCalledTimes(1)
      expect(result.current.freshness).toBe('current')
    })
    test('an outage keeps the old record, ages it to stale, follows up once, and recovers', async () => {
      global.fetch = jest.fn().mockResolvedValueOnce(answer(T0)).mockRejectedValue(new Error('offline')) as any
      const { result } = renderHook(() => useStandings({ refreshWhileVisible: true }))
      await settle()
      await settle(16 * 60_000)
      expect(global.fetch).toHaveBeenCalledTimes(4)
      expect(result.current).toMatchObject({ freshness: 'stale', snapshot: { fetchedAt: new Date(T0).toISOString() } })
      live()
      await settle(FIVE)
      expect(result.current.freshness).toBe('current')
    })
    test('an unchanged stale snapshot gets only one follow-up', async () => {
      global.fetch = jest.fn().mockResolvedValue(answer(T0 - 3_600_000)) as any
      renderHook(() => useStandings({ refreshWhileVisible: true }))
      await settle(FIVE - 1)
      expect(global.fetch).toHaveBeenCalledTimes(2)
    })
    test('unmount removes the timers and the listener', async () => {
      live()
      const remove = jest.spyOn(document, 'removeEventListener')
      const { unmount } = renderHook(() => useStandings({ refreshWhileVisible: true }))
      await settle()
      unmount()
      expect(remove).toHaveBeenCalledWith('visibilitychange', expect.any(Function))
      await settle(30 * 60_000)
      await act(async () => { state = 'visible'; document.dispatchEvent(new Event('visibilitychange')) })
      await settle(FIVE)
      expect(global.fetch).toHaveBeenCalledTimes(1)
    })
    test('without the option there is no refresh and no listener', async () => {
      live()
      const add = jest.spyOn(document, 'addEventListener')
      renderHook(() => useStandings())
      await settle(30 * 60_000)
      expect(global.fetch).toHaveBeenCalledTimes(1)
      expect(add).not.toHaveBeenCalledWith('visibilitychange', expect.any(Function))
    })
  })
})
