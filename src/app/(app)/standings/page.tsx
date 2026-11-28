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
      <header className="mb-6">
        <p className="eyebrow">Observed records</p>
        <h1 className="mt-1 text-2xl sm:text-3xl">Standings</h1>
        <p className="mt-2 text-xs leading-relaxed text-[var(--text-tertiary)]">
          Eastern and Western Conference tables with record, win percentage, games behind, last ten
          and streak, as the provider reports them.
        </p>
      </header>

      <ConferenceStandings />
    </div>
  )
}
