'use client'

import { useEffect, useState } from 'react'
import { loadStandings, STANDINGS_REVALIDATE_SECONDS, viewStandings, type StandingsSnapshot, type StandingsView } from '@/lib/standings'

/** Long enough for the regeneration a stale read triggers. */
const STALE_REREAD_MS = 15_000
const AGE_TICK_MS = 60_000

/**
 * Reads once when enabled. A stale answer gets one follow-up read, because ISR
 * serves the old copy to the request that triggers its refresh. Reads repeat
 * only while the caller says games are underway. The label is re-derived every
 * minute without a request, so an open page cannot stay "current".
 */
export function useStandings({ enabled = true, gamesUnderway = false }: { enabled?: boolean; gamesUnderway?: boolean } = {}): StandingsView & { loading: boolean } {
  const [snapshot, setSnapshot] = useState<StandingsSnapshot | null>(null)
  const [loading, setLoading] = useState(enabled)
  const [now, setNow] = useState(() => Date.now())

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    setLoading(true)
    let reread: ReturnType<typeof setTimeout> | null = null
    const read = async (followUp: boolean) => {
      const next = await loadStandings(null, controller.signal)
      if (controller.signal.aborted) return
      if (next) setSnapshot(next)
      setLoading(false)
      setNow(Date.now())
      if (followUp && next && viewStandings(next, new Date()).freshness === 'stale') {
        reread = setTimeout(() => void read(false), STALE_REREAD_MS)
      }
    }
    void read(true)
    const poll = gamesUnderway ? setInterval(() => void read(false), STANDINGS_REVALIDATE_SECONDS * 1000) : null
    const age = setInterval(() => setNow(Date.now()), AGE_TICK_MS)
    return () => {
      controller.abort()
      if (reread) clearTimeout(reread)
      if (poll) clearInterval(poll)
      clearInterval(age)
    }
  }, [enabled, gamesUnderway])

  return { ...viewStandings(snapshot, new Date(now)), loading }
}
