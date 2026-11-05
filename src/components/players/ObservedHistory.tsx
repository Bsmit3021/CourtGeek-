import Link from 'next/link'

import {
  PLAYER_HISTORY_WINDOWS,
  type PlayerHistory,
  type PlayerHistoryArtifact,
  type PlayerHistoryFreshness,
  type PlayerHistoryView,
  type PlayerHistoryWindow,
  type PlayerObservation,
} from '@/lib/courtgeekPlayerHistory'

/**
 * The player's recent OBSERVED game lines.
 *
 * Every number on this surface is a statistic a provider published for a
 * completed game. **Nothing here is a prediction, a projection or an
 * average** — the section says so in words, not only in a tooltip, because
 * this is the first player surface in the product and a reader has no way to
 * tell an observation from a forecast by looking at a number.
 *
 * It computes nothing. The rows, their order, the counts and the truncation
 * flag all arrive from `courtgeekPlayerHistory`, which reads the artifact the
 * Python publisher wrote. A mean or a per-36 rate calculated here would be a
 * statistic nobody specified and nobody benchmarked.
 *
 * Three rules it renders rather than papers over:
 *
 * - **A missing value is `—`, never `0`.** A published zero is `0`. The
 *   provider reporting no minutes for a player who scored twelve points is a
 *   real observed state and it reads as absent.
 * - **A DNP does not occupy a slot.** The window holds played games only;
 *   the DNP count is reported beside it, so "he sat out three of the last
 *   nine" survives rather than vanishing.
 * - **A short history is shown short.** Three games is an L10 of three games.
 *   No padding, no invented rows, and the sample size is always on screen.
 */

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
function FreshnessNote({ freshness }: { freshness: PlayerHistoryFreshness }) {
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
      ? ['Recently checked', `No completed game this site tracks is newer than this record${freshness.latest_game_at ? `'s latest game (${day(freshness.latest_game_at)})` : ''}. That does not confirm every game is included.`, false]
      : freshness.status === 'delayed'
        ? ['Behind', `${games(freshness.missing_games)} after ${freshness.latest_game_at ? day(freshness.latest_game_at) : 'the last observed game'} ${freshness.missing_games === 1 ? 'is' : 'are'} final on this site but not yet in this record (latest ${day(freshness.latest_missing_at)}).`, true]
        : freshness.status === 'stale'
          ? ['Not recently confirmed', `The daily results check has not succeeded recently, so games played since may be missing. Games are shown${through}.`, true]
          : [null, `Whether this record is current could not be confirmed. Games are shown${through}.`, false]

  return (
    <p
      data-freshness={freshness.status}
      className="mb-3 max-w-2xl text-xs leading-relaxed text-[var(--text-secondary)]"
    >
      {label ? (
        <strong
          className={`mr-1.5 font-numeric text-[10px] font-normal uppercase tracking-[0.1em] ${warn ? 'text-[var(--accent-warn)]' : 'text-[var(--text-primary)]'}`}
        >
          {label}
        </strong>
      ) : null}
      {label ? ' ' : null}
      {body} {published}
      {freshness.status === 'checked' || freshness.status === 'stale' ? checked : null}
    </p>
  )
}

/** A statistic, or the absence of one. Never a substituted zero. */
function stat(value: number | null): string {
  return value === null || !Number.isFinite(value)
    ? '—'
    : String(Number.isInteger(value) ? value : Number(value.toFixed(1)))
}

function opponent(observation: PlayerObservation): string {
  const name =
    observation.opponent_abbreviation ?? observation.opponent ?? 'Unavailable'
  if (observation.home === null) return name
  return `${observation.home ? 'vs' : '@'} ${name}`
}

const unavailableCopy: Record<
  Exclude<PlayerHistoryView['status'], 'observed'>,
  { heading: string; body: string }
> = {
  no_completed_appearances: {
    heading: 'No completed games observed',
    body:
      'This athlete is in the observation record but has not played a completed game this season. No line is shown, and none is inferred.',
  },
  athlete_unobserved: {
    heading: 'This athlete is not in the observation record',
    body:
      'No game line has been observed for this ESPN athlete ID. Coverage begins with the current season, so an older or inactive player will not appear.',
  },
  artifact_unavailable: {
    heading: 'Observed history is unpublished',
    body:
      'The player-history artifact has not been published, so no observations can be read. This is a gap in the pipeline, not a statement about this player.',
  },
}

export function ObservedHistory({
  view,
  freshness,
  basePath,
}: {
  view: PlayerHistoryView
  /** Absent when the caller has no freshness evidence; nothing is claimed. */
  freshness?: PlayerHistoryFreshness | null
  /** The current URL, so the window links keep the page's other parameters. */
  basePath: string
}) {
  const { window } = view
  const separator = basePath.includes('?') ? '&' : '?'

  return (
    <section
      id="observed-history"
      aria-labelledby="observed-history-title"
      className="mb-8 scroll-mt-20"
    >
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="observed-history-title" className="text-sm">
          Recent games{' '}
          <span className="ml-1 font-numeric text-[10px] uppercase tracking-[0.1em] text-[var(--text-tertiary)]">
            observed
          </span>
        </h2>
        <nav aria-label="Games shown" className="flex items-center gap-1">
          {PLAYER_HISTORY_WINDOWS.map(size => (
            <Link
              key={size}
              href={`${basePath}${separator}games=${size}`}
              prefetch={false}
              aria-current={size === window ? 'page' : undefined}
              className={
                size === window
                  ? 'inline-flex min-h-[44px] items-center px-2 font-numeric text-xs text-[var(--text-primary)] underline underline-offset-4'
                  : 'inline-flex min-h-[44px] items-center px-2 font-numeric text-xs text-[var(--text-secondary)] hover:text-[var(--text-primary)]'
              }
            >
              L{size}
            </Link>
          ))}
        </nav>
      </div>

      <p className="mb-3 max-w-2xl text-xs leading-relaxed text-[var(--text-secondary)]">
        Completed games only, oldest first. Every value is an{' '}
        <strong className="font-normal text-[var(--text-primary)]">
          observed
        </strong>{' '}
        statistic as the provider published it — not a prediction, a
        projection or an average. A game the player did not play is excluded
        from the window and counted separately. A statistic the provider did
        not publish shows as “—”, which is not zero.
      </p>

      {freshness && view.artifact ? <FreshnessNote freshness={freshness} /> : null}

      {view.status === 'observed' ? (
        <ObservedRows
          history={view.history}
          artifact={view.artifact}
          window={window}
        />
      ) : (
        <div role="status" className="card p-5">
          <h3 className="text-sm">{unavailableCopy[view.status].heading}</h3>
          <p className="mt-3 max-w-xl text-sm leading-relaxed text-[var(--text-secondary)]">
            {unavailableCopy[view.status].body}
          </p>
          {view.status === 'no_completed_appearances' ? (
            <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-3 text-xs sm:grid-cols-3">
              <div>
                <dt className="eyebrow">Games played</dt>
                <dd className="numeric mt-0.5 text-[var(--text-primary)]">0</dd>
              </div>
              <div>
                <dt className="eyebrow">Did not play</dt>
                <dd className="numeric mt-0.5 text-[var(--text-primary)]">
                  {view.history.dnp_games}
                </dd>
              </div>
              <div>
                <dt className="eyebrow">Basis</dt>
                <dd className="numeric mt-0.5 uppercase text-[var(--text-primary)]">
                  {view.history.basis}
                </dd>
              </div>
            </dl>
          ) : null}
          {view.artifact ? (
            <p className="mt-4 font-numeric text-[11px] text-[var(--text-tertiary)]">
              Observation record published {day(view.artifact.generated_at)} ·{' '}
              {view.artifact.athletes} athletes ·{' '}
              {view.artifact.observations} observations
            </p>
          ) : null}
        </div>
      )}
    </section>
  )
}

/** The distinct providers behind these rows, in first-seen order. */
function sources(observations: PlayerObservation[]): string[] {
  return [...new Set(observations.map(o => o.source))]
}

/** The most recent `observed_at` in the window. */
function latestObservedAt(observations: PlayerObservation[]): string {
  return observations
    .map(o => o.observed_at)
    .reduce((latest, value) => (value > latest ? value : latest))
}


/**
 * The observed rows and their footnotes.
 *
 * Split out so the non-null `history` and `artifact` arrive as props: the
 * union above narrows on `view.status`, and a destructured alias does not
 * carry that narrowing into every nested expression. Two parameters are
 * cheaper than a null check per cell.
 */
function ObservedRows({
  history,
  artifact,
  window,
}: {
  history: PlayerHistory
  artifact: PlayerHistoryArtifact
  window: PlayerHistoryWindow
}) {
  return (
    <>
      <div
        className="card overflow-x-auto"
        role="region"
        aria-label={`Last ${history.observations.length} observed games for ${history.identity.display_name}`}
        tabIndex={0}
      >
        <table>
          <caption className="sr-only">
            Observed game lines, oldest first. Missing values show as a
            dash.
          </caption>
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col">Opponent</th>
              <th scope="col" className="numeric text-right">
                MIN
              </th>
              <th scope="col" className="numeric text-right">
                PTS
              </th>
              <th scope="col" className="numeric text-right">
                REB
              </th>
              <th scope="col" className="numeric text-right">
                AST
              </th>
            </tr>
          </thead>
          <tbody>
            {history.observations.map(observation => (
              <tr key={observation.game_id}>
                <td className="whitespace-nowrap">
                  <Link
                    href={`/games/${observation.game_id}#player-box-scores`}
                    prefetch={false}
                    className="text-[var(--accent-info)] underline underline-offset-4"
                  >
                    {day(observation.date_utc)}
                  </Link>
                </td>
                <td className="whitespace-nowrap font-numeric text-xs">
                  {opponent(observation)}
                  {observation.starter ? (
                    <span className="ml-1.5 font-numeric text-[9px] uppercase tracking-[0.1em] text-[var(--accent-primary)]">
                      st
                    </span>
                  ) : null}
                </td>
                <td className="numeric text-right">
                  {stat(observation.minutes)}
                </td>
                <td className="numeric text-right">
                  {stat(observation.pts)}
                </td>
                <td className="numeric text-right">
                  {stat(observation.reb)}
                </td>
                <td className="numeric text-right">
                  {stat(observation.ast)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <dl className="mt-3 grid grid-cols-2 gap-x-6 gap-y-3 text-xs sm:grid-cols-4">
        <div>
          <dt className="eyebrow">Games shown</dt>
          <dd className="numeric mt-0.5 text-[var(--text-primary)]">
            {history.observations.length} of {history.completed_observations}
          </dd>
        </div>
        <div>
          <dt className="eyebrow">Window asked</dt>
          <dd className="numeric mt-0.5 text-[var(--text-primary)]">
            L{window}
          </dd>
        </div>
        <div>
          <dt className="eyebrow">Did not play</dt>
          <dd className="numeric mt-0.5 text-[var(--text-primary)]">
            {history.dnp_games}
          </dd>
        </div>
        <div>
          <dt className="eyebrow">Basis</dt>
          <dd className="numeric mt-0.5 uppercase text-[var(--text-primary)]">
            {history.basis}
          </dd>
        </div>
      </dl>

      <p className="mt-3 max-w-2xl text-xs leading-relaxed text-[var(--text-tertiary)]">
        {history.truncated
          ? `This window shows ${history.observations.length} of ${history.completed_observations} observed played games. The rest are not displayed here.`
          : `Every observed played game is shown: ${history.completed_observations} in total.`}
        {history.dnp_games
          ? ` A further ${history.dnp_games} completed ${history.dnp_games === 1 ? 'game is' : 'games are'} recorded as did-not-play and excluded from the window.`
          : ' No completed game is recorded as did-not-play.'}
      </p>

      <p className="mt-2 max-w-2xl font-numeric text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        Source{sources(history.observations).length === 1 ? '' : 's'}:{' '}
        {sources(history.observations).join(', ')} · observed through{' '}
        {day(latestObservedAt(history.observations))} · published{' '}
        {day(artifact.generated_at)} · schema v
        {artifact.schema_version} · {history.identity.provider} athlete
        ID {history.identity.athlete_id}
      </p>
    </>
  )
}
