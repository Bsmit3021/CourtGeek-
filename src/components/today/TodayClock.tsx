'use client'

import { useEffect, useState } from 'react'

/**
 * The New York wall clock beside the Today heading.
 *
 * Renders nothing on the server and on the first client pass, then the time,
 * so the static markup and the hydrated markup always agree. The zone is
 * `America/New_York`, so daylight saving is the platform's job, not ours.
 *
 * It re-renders on the minute and nothing else re-renders with it: the state
 * lives in this component, so the page and the cards around it are untouched.
 */

const formatter = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit', hour12: true,
})

/** Milliseconds until the next whole minute, so the displayed time turns over on the minute. */
export function msToNextMinute(now: number): number {
  return 60_000 - (now % 60_000)
}

/** "10:56 AM" in New York for the given instant. */
export function formatNewYorkTime(instant: Date): string {
  return formatter.format(instant)
}

export function TodayClock() {
  const [now, setNow] = useState<Date | null>(null)

  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    const tick = () => {
      setNow(new Date())
      timer = setTimeout(tick, msToNextMinute(Date.now()))
    }
    tick()
    return () => clearTimeout(timer)
  }, [])

  if (!now) return null
  return (
    <p className="flex items-baseline gap-2 font-numeric text-[11px] text-[var(--text-tertiary)]">
      <time dateTime={now.toISOString()} className="text-sm text-[var(--text-secondary)]">
        {formatNewYorkTime(now)}
      </time>
      <span>New York · ET</span>
    </p>
  )
}
