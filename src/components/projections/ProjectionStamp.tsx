'use client'

import { useEffect, useState, type ReactNode } from 'react'

import { etStamp } from '@/components/predictions/format'
import { Disclosure } from '@/components/primitives/Disclosure'
import { PROJECTION_STALE_AFTER_MS } from '@/lib/playerProjection'

/** What a season projection is based on and, judged in the reader's browser, whether it has aged. */
export function ProjectionStamp({ season, simulations, gamesPlayed, gamesRemaining, generatedAt, children }: {
  season: number
  simulations: number
  gamesPlayed: number
  gamesRemaining: number
  generatedAt: string
  /** Further method notes, shown with the simulation count. */
  children?: ReactNode
}) {
  const [now, setNow] = useState<number | null>(null)
  useEffect(() => setNow(Date.now()), [])
  // A finished season's projection has nothing left to refresh.
  const outdated = now !== null && gamesRemaining > 0 && now - Date.parse(generatedAt) > PROJECTION_STALE_AFTER_MS
  return (
    <div className="text-[11px] leading-relaxed text-[var(--text-tertiary)]">
      <p className="font-numeric">
        {season - 1}–{String(season).slice(2)} season ·{' '}
        {gamesPlayed === 0 ? 'preseason, team strength only' : `${gamesPlayed.toLocaleString()} games played, ${gamesRemaining.toLocaleString()} left`}
      </p>
      <p className="font-numeric">Updated {etStamp(generatedAt)}</p>
      {outdated ? <p role="status" data-stale="publication" className="text-[var(--accent-warn)]">Updated more than 36 hours ago and may be out of date.</p> : null}
      <Disclosure title="Methodology">
        <p data-simulations>{simulations.toLocaleString()} simulated seasons of the remaining games.</p>
        {children}
      </Disclosure>
    </div>
  )
}
