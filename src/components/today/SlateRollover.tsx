'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'

import { easternDay } from '@/lib/courtside'

/**
 * Today is rebuilt once a day. If the reader's Eastern date has moved past
 * the slate this build shows (a quiet day with no commit, or a late deploy),
 * say so and point to the reader's day, rather than presenting old games and
 * old lines as today's.
 */
export function SlateRollover({ day }: { day: string }) {
  const [today, setToday] = useState<string | null>(null)
  useEffect(() => setToday(easternDay(new Date().toISOString())), [])
  if (!today || today <= day) return null
  return (
    <p role="status" data-slate-rollover className="card mb-3 p-3 text-xs leading-relaxed text-[var(--text-secondary)]">
      <span className="text-[var(--accent-warn)]">Not today&apos;s slate.</span> These games are from the last published update.{' '}
      <Link href={`/games?date=${today}`} prefetch={false} className="text-[var(--accent-info)] underline underline-offset-4">Open today&apos;s games →</Link>
    </p>
  )
}
