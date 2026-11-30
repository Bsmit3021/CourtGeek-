'use client'

import { useEffect, useState } from 'react'

import { etStamp } from '@/components/predictions/format'
import { PROJECTION_STALE_AFTER_MS } from '@/lib/playerProjection'

/**
 * When a saved prediction was made, and, judged in the reader's browser,
 * whether the game has since started or the publication has aged.
 */
export function PredictionTiming({ issuedAt, tipoff, label = 'Issued' }: { issuedAt: string; tipoff: string; label?: string }) {
  const [now, setNow] = useState<number | null>(null)
  useEffect(() => {
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(timer)
  }, [])
  const started = now !== null && Date.parse(tipoff) <= now
  const outdated = now !== null && !started && now - Date.parse(issuedAt) > PROJECTION_STALE_AFTER_MS
  return (
    <div className="text-[11px] leading-relaxed">
      <p className="font-numeric text-[var(--text-tertiary)]">{label} {etStamp(issuedAt)}</p>
      {started ? <p role="status" data-stale="started" className="text-[var(--accent-warn)]">Tip-off time has passed. These are saved pre-game figures; they do not update during play.</p> : null}
      {outdated ? <p role="status" data-stale="publication" className="text-[var(--accent-warn)]">Issued more than 36 hours ago and may be out of date.</p> : null}
    </div>
  )
}
