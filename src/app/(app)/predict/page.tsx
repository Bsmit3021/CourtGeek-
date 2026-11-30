import Link from 'next/link'
import { Suspense } from 'react'

import { MatchupPicker, type ScheduledMeeting } from './MatchupPicker'
import { getGameForecasts, getPowerRatings } from '@/lib/artifacts'
import { getMatchups } from '@/lib/history'
import { etStamp } from '@/components/predictions/format'

export const metadata = { title: 'Head to head' }
export const dynamic = 'force-static'

/**
 * The next real fixture for each ordered pairing, keyed `HOME|AWAY`.
 *
 * A hypothetical matchup is more useful when it can hand the reader the
 * actual game: the picker answers "what if these two played", and this
 * answers "and they do, on the 14th". Built here, on the server, from the
 * schedule the page already ships — the picker stays a pure lookup.
 */
function nextMeetings(): Record<string, ScheduledMeeting> {
  const games = getGameForecasts()?.games ?? []
  const out: Record<string, ScheduledMeeting> = {}
  for (const game of games) {
    const key = `${game.home.abbreviation}|${game.away.abbreviation}`
    // Games arrive in schedule order, so the first one seen is the next one
    // played. Overwriting would leave the LAST meeting of the season here.
    if (!out[key]) {
      out[key] = { id: game.game_id, date: game.date_utc }
    }
  }
  return out
}

/** The pairings are rebuilt weekly; further behind the current ratings than this is out of date. */
const BEHIND_AFTER_MS = 8 * 24 * 3_600_000

export default function PredictPage() {
  const matchups = getMatchups()
  const ratings = getPowerRatings()
  const behind = !!matchups && !!ratings && Date.parse(ratings.generated_at) - Date.parse(matchups.generated_at) > BEHIND_AFTER_MS
  const scheduled = nextMeetings()

  if (!matchups) {
    return (
      <div className="card p-6">
        <h1 className="text-sm">Head-to-head predictions are unavailable</h1>
        <p className="mt-2 text-xs text-[var(--text-tertiary)]">
          No matchup predictions are published right now.
        </p>
      </div>
    )
  }

  return (
    <div>
      <header className="mb-6">
        <p className="eyebrow">Hypothetical matchup</p>
        <h1 className="mt-1 text-2xl">Head to head</h1>
        <p className="mt-2 max-w-2xl text-xs leading-relaxed text-[var(--text-secondary)]">
          Pick any two teams to see the game model’s prediction. This is not a scheduled game.
        </p>
        <p className="mt-1 font-numeric text-[11px] text-[var(--text-tertiary)]">
          Updated {etStamp(matchups.generated_at)}
        </p>
        {behind ? (
          <p role="status" data-stale="matchups" className="mt-2 max-w-2xl text-xs leading-relaxed text-[var(--accent-warn)]">
            Out of date: later results are not included, so these figures and ratings differ from the current{' '}
            <Link href="/projections#power-ratings" prefetch={false} className="underline underline-offset-4">power ratings</Link>{' '}
            and game predictions.
          </p>
        ) : null}
      </header>

      {/* The picker reads `?home=&away=` with useSearchParams, which on a
          static page renders client-side up to the nearest Suspense
          boundary. The fallback mirrors the picker card's shape so nothing
          jumps when it arrives. */}
      <Suspense fallback={<PickerFallback />}>
        <MatchupPicker data={matchups} scheduled={scheduled} />
      </Suspense>
    </div>
  )
}

function PickerFallback() {
  return (
    <div className="card p-4" aria-busy="true" aria-label="Loading the team picker">
      <div className="grid gap-3 sm:grid-cols-[1fr_auto_1fr] sm:items-end">
        <div className="skeleton-shimmer h-[3.75rem]" />
        <div className="skeleton-shimmer h-9 w-16" />
        <div className="skeleton-shimmer h-[3.75rem]" />
      </div>
    </div>
  )
}
