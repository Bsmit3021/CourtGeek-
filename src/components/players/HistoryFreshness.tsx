import { Disclosure } from '@/components/primitives/Disclosure'
import type { PlayerHistoryFreshness } from '@/lib/courtgeekPlayerHistory'

const day = (value: string) =>
  new Date(value).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    timeZone: 'America/New_York',
  })

/** A moment, to the minute, in the league's own time zone. */
const stamp = (value: string) =>
  `${new Date(value).toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: 'America/New_York',
  })} ET`

const games = (n: number) => `${n} completed ${n === 1 ? 'game' : 'games'}`

/**
 * How recent the record is, and when it was published.
 *
 * The status comes from `playerHistoryFreshness`, never from the age of
 * `generated_at`: a week without games leaves that timestamp old and the
 * record complete. The best it says is "recently checked", because no
 * evidence on the site proves every game is in the record. When the evidence
 * does not settle even that, only the publication time is shown.
 */
/** What "recently checked" does and does not mean, for a source note. */
export const freshnessCheckedNote = (freshness: PlayerHistoryFreshness): string =>
  `No completed game this site tracks is newer than this record${freshness.latest_game_at ? `'s latest game (${day(freshness.latest_game_at)})` : ''}. That does not confirm every game is included.`

export function HistoryFreshness({ freshness, detail = true }: {
  freshness: PlayerHistoryFreshness
  /** False where the page gathers every source note in one place. */
  detail?: boolean
}) {
  const published = (
    <>
      Published{' '}
      <time dateTime={freshness.published_at}>{stamp(freshness.published_at)}</time>.
    </>
  )
  const checked = freshness.checked_at ? (
    <>
      {' '}Results last checked{' '}
      <time dateTime={freshness.checked_at}>{stamp(freshness.checked_at)}</time>.
    </>
  ) : null
  const through = freshness.latest_game_at
    ? ` through ${day(freshness.latest_game_at)}`
    : ''

  const [label, body, warn] =
    freshness.status === 'checked'
      ? ['Recently checked', freshnessCheckedNote(freshness), false]
      : freshness.status === 'delayed'
        ? ['Behind', `${games(freshness.missing_games)} after ${freshness.latest_game_at ? day(freshness.latest_game_at) : 'the last observed game'} ${freshness.missing_games === 1 ? 'is' : 'are'} final on this site but not yet in this record (latest ${day(freshness.latest_missing_at)}).`, true]
        : freshness.status === 'stale'
          ? ['Not recently confirmed', `The daily results check has not succeeded recently, so games played since may be missing. Games are shown${through}.`, true]
          : [null, `Whether this record is current could not be confirmed. Games are shown${through}.`, false]

  // "Recently checked" needs no sentence on screen; every warning does.
  const quiet = freshness.status === 'checked'

  return (
    <div data-freshness={freshness.status} className="mb-3 max-w-2xl">
      <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
        {label ? (
          <strong
            className={`mr-1.5 font-numeric text-[10px] font-normal uppercase tracking-[0.1em] ${warn ? 'text-[var(--accent-warn)]' : 'text-[var(--text-primary)]'}`}
          >
            {label}
          </strong>
        ) : null}
        {label ? ' ' : null}
        {quiet ? null : <>{body} </>}{published}
        {freshness.status === 'checked' || freshness.status === 'stale' ? checked : null}
      </p>
      {quiet && detail ? <Disclosure title="Source information"><p>{body}</p></Disclosure> : null}
    </div>
  )
}
