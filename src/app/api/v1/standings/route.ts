import { NextResponse } from 'next/server'

import { fetchStandings } from '@/lib/standings'

export const dynamic = 'force-static'
/* Literal: Next reads this statically. Equals STANDINGS_REVALIDATE_SECONDS. */
export const revalidate = 300

/**
 * At most one ESPN read per window, and only when someone asks. Retention is the
 * platform's ISR cache, not process memory. A runtime throw is deliberate: a
 * failed regeneration leaves the last good snapshot and its timestamps in place,
 * whereas a 200 with an error would overwrite them.
 *
 * Each deployment starts its own ISR cache, so a build during an outage has no
 * earlier snapshot. It answers 200 `unavailable` with no timestamps: throwing
 * would fail the deploy, and a 503 would drop the route from ISR for the whole
 * deployment, sending every visitor to ESPN. The first successful refresh
 * replaces it.
 */
export async function GET() {
  const result = await fetchStandings()
  if (result.status === 'ok') return NextResponse.json(result)
  if (process.env.NEXT_PHASE === 'phase-production-build') {
    return NextResponse.json({ status: 'unavailable', reason: result.reason })
  }
  throw new Error(`Standings ${result.reason}: ${result.detail}`)
}
