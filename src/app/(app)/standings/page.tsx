import Link from 'next/link'

import { ConferenceStandings } from '@/components/standings/ConferenceStandings'

export const metadata = { title: 'Standings' }
export const dynamic = 'force-static'

/**
 * Conference standings: observed records from ESPN, read through
 * `src/lib/standings.ts` and refreshed in the browser off `/api/v1/standings`.
 *
 * The page itself is static. The tables are a client island because the records
 * change during games and a prerendered table would be wrong within minutes;
 * the route's own 5-minute ISR window is the only thing that ever calls ESPN.
 *
 * Nothing modelled belongs here — no projected finish, no playoff odds, no
 * evidence panel. Those live on the forecast surfaces, which read different
 * artifacts, and mixing them would make an observed table look like a
 * prediction.
 */
export default function StandingsPage() {
  return (
    <div>
      <header className="mb-4">
        <p className="eyebrow">Actual results</p>
        <h1 className="mt-1 text-2xl">Standings</h1>
        <p className="mt-2 text-xs leading-relaxed text-[var(--text-secondary)]">
          Current-season conference records, as ESPN reports them.
        </p>
        <Link href="/season#projected-standings" prefetch={false}
          className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
          Looking for projected standings? →
        </Link>
      </header>

      <ConferenceStandings />
    </div>
  )
}
