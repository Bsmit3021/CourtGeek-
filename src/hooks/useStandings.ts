'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { loadStandings, STANDINGS_REVALIDATE_SECONDS, viewStandings, type StandingsSnapshot, type StandingsView } from '@/lib/standings'

const REFRESH_MS = STANDINGS_REVALIDATE_SECONDS * 1000
/** Long enough for the regeneration a stale read triggers. */
const STALE_REREAD_MS = 15_000
const AGE_TICK_MS = 60_000

/**
 * Reads once when enabled. With `refreshWhileVisible` it reads again five
 * minutes after the last read, only while the tab is visible, and catches up
 * when an overdue tab returns. All of it hits the route's cache, not ESPN.
 *
 * A stale answer gets one follow-up per snapshot, because ISR serves the old
 * copy to the request that triggers its refresh. A failed read keeps the current
 * snapshot. The label is re-derived every minute without a request.
 *
 * `failed` says the latest read did not land, including one that timed out;
 * `retry` reads again at once and leaves the schedule to follow from it.
 */
export function useStandings({ enabled = true, refreshWhileVisible = false }: { enabled?: boolean; refreshWhileVisible?: boolean } = {}): StandingsView & { loading: boolean; failed: boolean; retry: () => void } {
  const [snapshot, setSnapshot] = useState<StandingsSnapshot | null>(null)
  const [loading, setLoading] = useState(enabled)
  const [now, setNow] = useState(() => Date.now())
  const [failed, setFailed] = useState(false)
  const readNow = useRef<() => void>(() => {})
  const retry = useCallback(() => readNow.current(), [])

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    setLoading(true)
    const visible = () => document.visibilityState === 'visible'
    let inFlight = false
    let lastRead: number | null = null
    let followedUp: string | null = null
    let refreshTimer: ReturnType<typeof setTimeout> | undefined
    let followTimer: ReturnType<typeof setTimeout> | undefined

    const schedule = () => {
      clearTimeout(refreshTimer)
      if (!refreshWhileVisible || !visible()) return
      const wait = lastRead === null ? 0 : Math.max(0, lastRead + REFRESH_MS - Date.now())
      refreshTimer = setTimeout(() => void read(), wait)
    }
    const read = async () => {
      if (inFlight) return
      inFlight = true
      clearTimeout(followTimer)
      const next = await loadStandings(null, controller.signal)
      if (controller.signal.aborted) return
      inFlight = false
      lastRead = Date.now()
      if (next) setSnapshot(next)
      setFailed(!next)
      setLoading(false)
      setNow(lastRead)
      if (next && next.fetchedAt !== followedUp && viewStandings(next, new Date()).freshness === 'stale') {
        followedUp = next.fetchedAt
        followTimer = setTimeout(() => { if (visible()) void read() }, STALE_REREAD_MS)
      }
      schedule()
    }
    const onVisibility = () => {
      setNow(Date.now())
      if (visible()) schedule()
      else {
        clearTimeout(refreshTimer)
        clearTimeout(followTimer)
      }
    }

    readNow.current = () => {
      setLoading(true)
      void read()
    }
    if (!refreshWhileVisible || visible()) void read()
    if (refreshWhileVisible) document.addEventListener('visibilitychange', onVisibility)
    const age = setInterval(() => setNow(Date.now()), AGE_TICK_MS)
    return () => {
      readNow.current = () => {}
      controller.abort()
      clearTimeout(refreshTimer)
      clearTimeout(followTimer)
      clearInterval(age)
      document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [enabled, refreshWhileVisible])

  return { ...viewStandings(snapshot, new Date(now)), loading, failed, retry }
}
