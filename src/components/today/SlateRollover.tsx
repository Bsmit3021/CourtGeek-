'use client'

import Link from 'next/link'
import { useEffect, useState, type ReactNode } from 'react'

import { dayLabel } from '@/lib/format'
import { nbaDay } from '@/lib/slate'

/**
 * Wait until just past the next whole minute. The 1:00 AM ET switch falls on
 * a minute boundary, so this lands on it exactly (to within the timer's own
 * jitter) without a busy clock. No network.
 */
export const msToNextMinute = (now: number) => 60_000 - (now % 60_000) + 25

/**
 * The reader's NBA day, kept current while the page stays open: re-read every
 * minute and on wake, refocus or return to the tab, so a page opened before
 * 1:00 AM ET (or across machine sleep) rolls over without a reload.
 * Null until mounted, because a static page cannot know the reader's clock.
 */
export function useNbaDay(): string | null {
  const [today, setToday] = useState<string | null>(null)
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    const check = () => {
      setToday(nbaDay(new Date()))
      clearTimeout(timer)
      timer = setTimeout(check, msToNextMinute(Date.now()))
    }
    check()
    // A timer can pause across machine sleep; any return re-reads the clock.
    const events = ['focus', 'pageshow', 'visibilitychange'] as const
    for (const event of events) window.addEventListener(event, check)
    return () => {
      clearTimeout(timer)
      for (const event of events) window.removeEventListener(event, check)
    }
  }, [])
  return today
}

/**
 * At 1:00 AM ET the reader's NBA day moves on. The build bundles the next
 * published slate day, so the page switches to it then, in the browser, with
 * no rebuild. Past every bundled day (publication delayed for more than a
 * day), the build's players and lines are withdrawn rather than presented as
 * today's: the header shows the reader's real NBA date and a truthful
 * "not published yet" state replaces the list.
 */
export function SlateRollover({ day, search, next, children }: {
  day: string
  search?: ReactNode
  /** The next published slate day, bundled in the same build. */
  next?: { day: string; view: ReactNode }
  children?: ReactNode
}) {
  const today = useNbaDay()
  if (!today || today <= day) return <>{children}</>
  // The first published day on or after the reader's NBA day (as lib/slate.ts).
  if (next && today <= next.day) return <div data-slate-day={next.day}>{next.view}</div>
  return (
    <div data-slate-rollover>
      <header className="mb-5 flex flex-wrap items-end justify-between gap-2">
        <div>
          <p className="eyebrow">{dayLabel(today)}</p>
          <h1 className="mt-1 text-2xl">Today&apos;s player props</h1>
        </div>
      </header>
      {search}
      <section role="status" className="card mb-6 p-4" aria-labelledby="slate-pending">
        <h2 id="slate-pending" className="text-sm">Today&apos;s slate isn&apos;t published yet</h2>
        <p className="mt-2 text-sm text-[var(--text-secondary)]">
          The {dayLabel(day)} players and lines are hidden because they are not today&apos;s. The {dayLabel(today)} slate
          usually publishes shortly after 1:00 AM ET.
        </p>
        <div className="mt-2 flex flex-wrap gap-x-4">
          <Link href={`/games?date=${today}`} prefetch={false} className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">Open today&apos;s games →</Link>
          <button type="button" onClick={() => window.location.reload()} className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">Check again</button>
        </div>
      </section>
    </div>
  )
}
