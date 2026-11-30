'use client'

import Link from 'next/link'

import { SidewaysScroll } from '@/components/primitives/SidewaysScroll'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import { StandingsRetry } from '@/components/standings/StandingsRetry'
import { useStandings } from '@/hooks/useStandings'
import {
  retrievedLabel,
  type Conference,
  type StandingsView,
  type TeamStanding,
} from '@/lib/standings'

/**
 * The Eastern and Western Conference tables.
 *
 * **Every number here is observed, published by ESPN, and nothing on this
 * surface is modelled.** The forecast does not read standings and standings do
 * not read the forecast, so no projected finish, expected record or playoff
 * probability belongs on this page. That separation is the whole reason the
 * adapter is a contract of its own (`src/lib/standings.ts`).
 *
 * The order is ESPN's `playoffSeed`, which carries the league's own tiebreaks,
 * and it is never re-derived from win percentage: two teams on .600 are not
 * interchangeable, and this page has no way to break that tie correctly.
 * When ESPN's seeds do not come through as a clean 1–15 the adapter reports
 * `conferenceRank: null`, the rank column reads `—`, and the note says the
 * order is the provider's listing rather than a verified seeding.
 *
 * A missing value is a dash, never a zero. `0-0` is a real record and prints
 * as such; an absent streak prints as `—`, because "no streak recorded" and
 * "no games won or lost in a row" are different states.
 */

/** Seeds 1–6 are in; 7–10 play in. The line is drawn under 6 and under 10. */
const PLAYOFF_CUT = 6
const PLAY_IN_CUT = 10

const CONFERENCE_NAME: Record<Conference, string> = {
  East: 'Eastern Conference',
  West: 'Western Conference',
}

/** ESPN's own three decimals without the leading zero — .732, as every table prints it. */
export const winPercentage = (value: number | null): string =>
  value === null ? '—' : value.toFixed(3).replace(/^0/, '')

/** The leader is level with itself, and ESPN prints that as a dash, not 0.0. */
export const behind = (value: number | null): string =>
  value === null ? '—' : value === 0 ? '—' : value % 1 === 0 ? String(value) : value.toFixed(1)

const run = (value: number | null): string =>
  value === null ? '—' : `${value > 0 ? 'W' : 'L'}${Math.abs(value)}`

const lastTen = (value: TeamStanding['lastTen']): string =>
  value === null ? '—' : `${value.wins}–${value.losses}`

function Row({ team, rank }: { team: TeamStanding; rank: number }) {
  // The cut lines mark where the bracket changes shape. They are drawn from the
  // ROW NUMBER, not from `conferenceRank`: when ESPN's seeds are unverified the
  // rank column is already a dash, and a cut line under an unverified order
  // would assert a bracket the data does not support.
  const cut = rank === PLAYOFF_CUT || rank === PLAY_IN_CUT
  return (
    <tr className={cut ? 'border-b-2 border-b-[var(--border-hover)]' : undefined}>
      <td className="numeric w-8 px-1 text-right text-[var(--text-tertiary)] sm:px-2">
        {team.conferenceRank ?? '—'}
      </td>
      <td className="px-0.5 sm:px-2">
        <Link
          href={`/teams/${team.abbreviation}`}
          prefetch={false}
          className="flex min-h-[32px] items-center gap-1.5 hover:text-[var(--accent-brand)] sm:gap-2"
        >
          <TeamLogo logo={team.logo} abbreviation={team.abbreviation} name={team.name} size={22} decorative />
          {/* A phone shows the code; the full name is always what is read out. */}
          <span aria-hidden="true" className="font-numeric text-xs uppercase tracking-wide sm:hidden">{team.abbreviation}</span>
          <span className="sr-only whitespace-nowrap sm:not-sr-only sm:whitespace-nowrap">{team.name}</span>
        </Link>
      </td>
      <td className="numeric px-1 text-right sm:px-2">{team.wins}</td>
      <td className="numeric px-1 text-right sm:px-2">{team.losses}</td>
      <td className="numeric px-1 text-right sm:px-2">{winPercentage(team.winPct)}</td>
      <td className="numeric px-1 text-right sm:px-2">{behind(team.gamesBehind)}</td>
      <td className="numeric whitespace-nowrap px-1 text-right sm:px-2">{lastTen(team.lastTen)}</td>
      <td className="numeric px-1 text-right sm:px-2">{run(team.streak)}</td>
    </tr>
  )
}

function ConferenceTable({ conference, teams }: { conference: Conference; teams: TeamStanding[] }) {
  return (
    <section className="card min-w-0 px-2 py-3 sm:p-4" aria-labelledby={`standings-${conference.toLowerCase()}`}>
      <h2 id={`standings-${conference.toLowerCase()}`} className="mb-3 text-sm">
        {CONFERENCE_NAME[conference]}
      </h2>
      {/* Tighter on a phone, so all eight columns fit 320px with no record broken in two. */}
      {/* Scrolls on its own only if enlarged text outgrows the card. */}
      <SidewaysScroll label={`${CONFERENCE_NAME[conference]} standings table`}>
      <table className="max-sm:[&_td]:text-xs max-sm:[&_th]:tracking-normal">
        <caption className="sr-only">
          {CONFERENCE_NAME[conference]} standings in the provider&rsquo;s seed order, with wins,
          losses, win percentage, games behind the leader, the last ten games and the current
          streak. A heavier line sits under 6th and under 10th place.
        </caption>
        <thead>
          <tr>
            <th scope="col" className="numeric w-8 px-1 text-right sm:px-2">#</th>
            <th scope="col" className="px-0.5 sm:px-2">Team</th>
            <th scope="col" className="numeric px-1 text-right sm:px-2">W</th>
            <th scope="col" className="numeric px-1 text-right sm:px-2">L</th>
            <th scope="col" className="numeric px-1 text-right sm:px-2"><abbr title="Win percentage" className="no-underline">PCT</abbr></th>
            <th scope="col" className="numeric px-1 text-right sm:px-2"><abbr title="Games behind the conference leader" className="no-underline">GB</abbr></th>
            <th scope="col" className="numeric px-1 text-right sm:px-2"><abbr title="Last 10 games" className="no-underline">L10</abbr></th>
            <th scope="col" className="numeric px-1 text-right sm:px-2"><abbr title="Current streak" className="no-underline">STRK</abbr></th>
          </tr>
        </thead>
        <tbody>
          {teams.map((team, index) => (
            <Row key={team.espnTeamId} team={team} rank={index + 1} />
          ))}
        </tbody>
      </table>
      </SidewaysScroll>
    </section>
  )
}

/** What the reader may believe about these numbers, in words rather than a colour. */
function ProvenanceNote({ standings }: { standings: StandingsView & { failed: boolean } }) {
  const { snapshot, freshness } = standings
  if (!snapshot) return null
  const unverified = snapshot.teams.some(team => team.conferenceRank === null)
  return (
    <p role="status" className="mt-4 text-xs leading-relaxed text-[var(--text-secondary)]">
      {snapshot.seasonLabel ?? snapshot.season} season, observed standings from ESPN, last retrieved{' '}
      {retrievedLabel(snapshot.fetchedAt)}. Rechecked about every 5 minutes while this page is open,
      not instantly. Nothing on this page is a projection.
      {unverified ? (
        <>
          {' '}The provider&rsquo;s seeds did not come through as a clean 1–15, so the rank column is
          blank and the rows are in the order ESPN listed them, not a verified seeding.
        </>
      ) : null}
      {freshness === 'stale' ? (
        <strong className="font-medium text-[var(--text-primary)]">
          {' '}Stale: these records may be out of date.
        </strong>
      ) : null}
      {standings.failed ? ' The latest refresh failed; these are the last records retrieved.' : ''}
    </p>
  )
}

export function ConferenceStandings() {
  const standings = useStandings({ refreshWhileVisible: true })
  const teams = standings.snapshot?.teams ?? []
  const east = teams.filter(team => team.conference === 'East')
  const west = teams.filter(team => team.conference === 'West')

  if (!east.length || !west.length) {
    const waiting = standings.loading && !standings.failed
    return (
      <div className="card p-6">
        <div role="status">
          <p className="text-sm">
            {waiting ? 'Loading current-season standings from ESPN.' : 'Standings are unavailable'}
          </p>
          {waiting ? null : (
            <p className="mt-2 text-xs leading-relaxed text-[var(--text-tertiary)]">
              {standings.failed
                ? 'The standings request failed or took too long.'
                : 'The provider did not return a complete set of thirty teams.'}{' '}
              No earlier season and no partial conference is shown in its place; the table returns
              when a later refresh succeeds.
            </p>
          )}
        </div>
        <StandingsRetry standings={standings} show={!waiting} />
      </div>
    )
  }

  return (
    <div>
      <p className="mb-3 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        PCT win percentage · GB games behind first place · L10 last 10 games · STRK current win (W) or loss (L) streak
      </p>
      <div className="grid gap-4 xl:grid-cols-2">
        <ConferenceTable conference="East" teams={east} />
        <ConferenceTable conference="West" teams={west} />
      </div>
      <p className="mt-3 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        The heavier lines under 6th and 10th place separate direct playoff places (1–6) from play-in
        places (7–10) in the current order. They describe today, not a forecast of how the season ends.
      </p>
      <ProvenanceNote standings={standings} />
      <StandingsRetry standings={standings} show={standings.failed} />
    </div>
  )
}
