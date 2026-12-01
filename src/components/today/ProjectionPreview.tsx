'use client'

import Link from 'next/link'
import { useEffect, useState } from 'react'

import { etStamp } from '@/components/predictions/format'
import { ProjectionCards } from '@/components/predictions/ProjectionCards'
import { hasRanges, ProjectionConditions } from '@/components/predictions/ProjectionTable'
import type { PublicGame } from '@/lib/betaForecastSchema'
import { PROJECTION_STALE_AFTER_MS, PROJECTION_TIMING } from '@/lib/playerProjection'
import { previewRows } from '@/lib/projectionPreview'

/**
 * A few of the published player estimates, with the way to all of them. It keeps
 * the same cards, issue times and limits as Predictions.
 */
export function ProjectionPreview({ games, generatedAt }: {
  /** From `previewGames`; empty when nothing is published. */
  games: PublicGame[]
  generatedAt: string | null
}) {
  const [now, setNow] = useState<number | null>(null)
  useEffect(() => {
    setNow(Date.now())
    const timer = setInterval(() => setNow(Date.now()), 60_000)
    return () => clearInterval(timer)
  }, [])
  const rows = previewRows(games, now)
  const outdated = now !== null && generatedAt !== null && now - Date.parse(generatedAt) > PROJECTION_STALE_AFTER_MS

  return (
    <section aria-labelledby="projection-preview-title" data-projection-preview className="mt-6">
      <div className="flex flex-wrap items-center justify-between gap-x-3">
        <h2 id="projection-preview-title" className="text-base">Player projections</h2>
        <Link href="/forecast" prefetch={false} className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">All predictions →</Link>
      </div>
      {rows.length ? (
        <>
          <p className="mb-2 text-[11px] leading-relaxed text-[var(--text-secondary)]">
            Highest projected points in games not yet started. Experimental: testing was inconclusive, so no accuracy figure or
            verified probability is claimed.{generatedAt ? ` Published ${etStamp(generatedAt)}.` : ''}
          </p>
          {outdated ? <p role="status" data-stale="publication" className="mb-2 text-xs text-[var(--accent-warn)]">This publication is more than 36 hours old and may be out of date.</p> : null}
          <ProjectionCards rows={rows} label="Player projection preview" now={now} photoContext="today-props" />
          <div className="mt-2"><ProjectionConditions ranges={hasRanges(rows.map((r) => r.player))} /></div>
        </>
      ) : (
        <p role="status" data-preview-unavailable className="card p-4 text-sm text-[var(--text-secondary)]">
          No player projections for upcoming games are published right now. {PROJECTION_TIMING}
        </p>
      )}
    </section>
  )
}
