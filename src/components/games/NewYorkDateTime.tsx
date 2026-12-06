'use client'

import { useEffect, useState } from 'react'

import { msToNextMinute } from '@/components/today/TodayClock'

const dateFormatter = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', weekday: 'long', month: 'long', day: 'numeric',
})
const timeFormatter = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit', hour12: true,
})

/**
 * Today's New York date and time, rendered on the client so the static page
 * never shows a stale build-time value. Empty on the first pass to match the server.
 */
export function NewYorkDateTime() {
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
    <p className="mt-1 font-numeric text-[11px] text-[var(--text-tertiary)]">
      <time dateTime={now.toISOString()}>{dateFormatter.format(now)} · {timeFormatter.format(now)} ET</time>
    </p>
  )
}
