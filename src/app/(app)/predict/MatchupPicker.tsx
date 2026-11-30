'use client'

import Link from 'next/link'
import { useSearchParams } from 'next/navigation'
import { useEffect, useMemo, useState } from 'react'

import { ProbabilityBar } from '@/components/forecast/ProbabilityBar'
import { AnimatedNumber } from '@/components/motion/AnimatedNumber'
import { StatTile } from '@/components/primitives/StatTile'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import { gameDate, gameTime, num, signed } from '@/lib/format'
import type { Matchups } from '@/lib/history'

export interface ScheduledMeeting {
  id: string
  date: string
}

type Team = Matchups['teams'][number]

export interface Pair {
  home: string
  away: string
}

/**
 * The pairing the page opens on: `?home=&away=` when both name a published
 * team (any case, and not the same team twice), otherwise the first two by
 * name. An unknown code falls back rather than failing — a link from an
 * archived game between two relocated franchises should still land on a
 * working picker.
 */
export function initialPair(
  teams: Team[],
  home: string | null,
  away: string | null,
): Pair {
  const known = (value: string | null): string | null => {
    const key = (value ?? '').toUpperCase()
    return teams.some((t) => t.abbreviation === key) ? key : null
  }
  const h = known(home) ?? teams[0]?.abbreviation ?? ''
  const wanted = known(away)
  const a =
    wanted && wanted !== h
      ? wanted
      : (teams.find((t) => t.abbreviation !== h)?.abbreviation ?? '')
  return { home: h, away: a }
}

/**
 * Keep the address bar naming the pairing, so it can be shared or reloaded.
 *
 * Native `replaceState` rather than `router.replace`: Next's router
 * integrates with it (useSearchParams follows), it is synchronous, and it
 * costs no round-trip — the router version refetches the route payload on
 * every select change, for a page whose data is already in hand.
 */
function syncUrl(pair: Pair) {
  if (typeof window === 'undefined') return
  const query = new URLSearchParams({ home: pair.home, away: pair.away })
  window.history.replaceState(null, '', `?${query.toString()}`)
}

/**
 * Head-to-head: pick any two franchises, get the forecast.
 *
 * **Every pairing is precomputed and shipped as static JSON.** 870 ordered
 * pairs is a 115KB file, and a lookup cannot disagree with the game
 * forecasts the way a second inference path would. This is the same
 * reasoning the playoff layer uses to enumerate reachable pairings rather
 * than caching lazily — and it means this page needs no server round-trip
 * and works offline.
 *
 * The venue toggle is real, not cosmetic: home court is the single largest
 * non-rating term in the model, and swapping it is what makes the surface
 * honest about a neutral-court question having no answer here.
 *
 * The pairing is also the URL (`?home=&away=`), so game pages, team pages
 * and the home page's quick picks can deep-link into it.
 */
export function MatchupPicker({
  data,
  scheduled = {},
}: {
  data: Matchups
  scheduled?: Record<string, ScheduledMeeting>
}) {
  const teams = useMemo(
    () => [...data.teams].sort((a, b) => a.name.localeCompare(b.name)),
    [data.teams],
  )
  const params = useSearchParams()
  // The static page is prerendered without a query, so the first render must be
  // too: reading the URL during it made the browser disagree with the server.
  const [pair, setPair] = useState<Pair>(() => initialPair(teams, null, null))
  const queryHome = params?.get('home') ?? null
  const queryAway = params?.get('away') ?? null
  useEffect(() => {
    setPair(initialPair(teams, queryHome, queryAway))
  }, [teams, queryHome, queryAway])
  const homeKey = pair.home
  const awayKey = pair.away

  const lookup = useMemo(() => {
    const map = new Map<string, Matchups['matchups'][number]>()
    for (const m of data.matchups) map.set(`${m.home}|${m.away}`, m)
    return map
  }, [data.matchups])

  const home = teams.find((t) => t.abbreviation === homeKey)
  const away = teams.find((t) => t.abbreviation === awayKey)
  const result = lookup.get(`${homeKey}|${awayKey}`)
  const fixture = scheduled[`${homeKey}|${awayKey}`]

  const choose = (next: Pair) => {
    setPair(next)
    syncUrl(next)
  }
  const setHome = (value: string) => choose({ home: value, away: awayKey })
  const setAway = (value: string) => choose({ home: homeKey, away: value })
  const swap = () => choose({ home: awayKey, away: homeKey })

  return (
    <div>
      <div className="card p-4">
        <div className="grid gap-3 sm:grid-cols-[1fr_auto_1fr] sm:items-end">
          <Picker
            label="Away team"
            value={awayKey}
            onChange={setAway}
            teams={teams}
            disabled={homeKey}
          />
          <button
            type="button"
            onClick={swap}
            className="min-h-[44px] rounded-full border border-[var(--border-color)] px-4 text-xs text-[var(--text-secondary)] transition-colors hover:border-[var(--border-hover)] hover:text-[var(--text-primary)]"
            aria-label="Swap home and away"
            title="Swap which team is at home"
          >
            Swap
          </button>
          <Picker
            label="Home team"
            value={homeKey}
            onChange={setHome}
            teams={teams}
            disabled={awayKey}
          />
        </div>
      </div>

      {home && away && result ? (
        <div className="card mt-4 p-5">
          <div className="mb-4 grid grid-cols-[1fr_auto_1fr] items-start gap-2 sm:gap-4">
            <Side team={away} elo={data.elo[away.abbreviation]} venue="Away" />
            <span className="self-center font-numeric text-xs text-[var(--text-tertiary)]">
              at
            </span>
            <Side team={home} elo={data.elo[home.abbreviation]} venue="Home" align="right" />
          </div>

          <p className="eyebrow mb-1.5">Win chance</p>

          <ProbabilityBar
            awayLabel={away.abbreviation}
            homeLabel={home.abbreviation}
            pHome={result.p_home}
          />

          <dl className="mt-5 grid grid-cols-2 gap-4 border-t border-[var(--border-color)] pt-4 sm:grid-cols-4">
            <StatTile dl label="Projected margin">
              {result.exp_margin >= 0 ? home.abbreviation : away.abbreviation}{' '}
              <AnimatedNumber
                value={Math.abs(result.exp_margin)}
                format={(v) => signed(v)}
              />
            </StatTile>
            <StatTile dl label="Projected total">
              <AnimatedNumber
                value={result.exp_total}
                format={(v) => num(v, 1)}
              />
            </StatTile>
            <StatTile dl label="Projected score">
              <AnimatedNumber value={result.exp_away_score} />
              {'–'}
              <AnimatedNumber value={result.exp_home_score} />
            </StatTile>
            <StatTile dl label="Rating difference" hint="Home minus away">
              <AnimatedNumber
                value={
                  (data.elo[home.abbreviation] ?? 1500) -
                  (data.elo[away.abbreviation] ?? 1500)
                }
                format={(v) => signed(v, 0)}
              />
            </StatTile>
          </dl>

          {/* What the published figures assume. The artifact's own note calls them
              neutral-court, but they are built with home-court advantage, so it is
              shown as published and corrected rather than repeated as fact. */}
          <p className="mt-4 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            The home team gets the model’s home-court advantage; swap the teams to move it. Recent form and rest are taken
            as of the update date, not for any real game date. Injuries are not inputs.
          </p>
          <details className="text-[11px] text-[var(--text-tertiary)]">
            <summary className="min-h-[44px] cursor-pointer py-3 text-xs text-[var(--accent-info)]">Published note</summary>
            <p className="leading-relaxed">“{data.note}” The “neutral-court” wording does not match these figures, which include home-court advantage.</p>
          </details>

          {/* When the hypothetical is also a real fixture, hand the reader
              the real one. This surface is a lookup at current ratings; the
              game page carries the schedule, the series history and both
              sides' form. */}
          {fixture ? (
            <Link
              href={`/games/${fixture.id}`}
              className="mt-3 inline-flex items-center gap-1.5 text-xs text-[var(--accent-info)] hover:underline"
            >
              Scheduled meeting: {gameDate(fixture.date)}, {gameTime(fixture.date)}
              <svg
                width="10" height="10" viewBox="0 0 24 24" fill="none"
                stroke="currentColor" strokeWidth="2.5" aria-hidden="true"
              >
                <path d="M9 6l6 6-6 6" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </Link>
          ) : (
            <p className="mt-3 font-numeric text-[11px] text-[var(--text-tertiary)]">
              No scheduled game with this home and away order.
            </p>
          )}
        </div>
      ) : (
        <p className="card mt-4 p-4 text-xs text-[var(--text-tertiary)]">
          Pick two different teams to see a forecast.
        </p>
      )}
    </div>
  )
}

function Picker({
  label,
  value,
  onChange,
  teams,
  disabled,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  teams: Matchups['teams']
  disabled: string
}) {
  const id = `picker-${label.replace(/\s+/g, '-').toLowerCase()}`
  return (
    <div>
      <label htmlFor={id} className="eyebrow mb-1.5 block">
        {label}
      </label>
      <select
        id={id}
        value={value}
        onChange={(event) => onChange(event.target.value)}
        className="min-h-[44px] w-full min-w-0 rounded-full border border-[var(--border-color)] bg-[var(--input-bg)] px-3 text-xs text-[var(--text-primary)] focus-visible:border-[var(--accent-brand)]"
      >
        {teams.map((team) => (
          <option
            key={team.abbreviation}
            value={team.abbreviation}
            disabled={team.abbreviation === disabled}
          >
            {team.name}
          </option>
        ))}
      </select>
    </div>
  )
}

function Side({
  team,
  elo,
  venue,
  align = 'left',
}: {
  team: Matchups['teams'][number]
  elo?: number
  venue: 'Home' | 'Away'
  align?: 'left' | 'right'
}) {
  return (
    <Link
      href={`/teams/${team.abbreviation}`}
      prefetch={false}
      className={`flex min-h-[44px] min-w-0 flex-col gap-2 sm:flex-row sm:items-center sm:gap-3 ${
        align === 'right' ? 'items-end text-right sm:flex-row-reverse' : 'items-start'
      }`}
    >
      <TeamLogo
        logo={team.logo}
        abbreviation={team.abbreviation}
        name={team.name}
        size={40}
      />
      <span className="min-w-0">
        <span className="block text-sm leading-snug text-[var(--text-primary)] underline-offset-4 hover:underline">{team.name}</span>
        <span className="numeric block text-[11px] text-[var(--text-tertiary)]">
          {venue} · Rating {elo !== undefined ? Math.round(elo) : '—'}
        </span>
      </span>
    </Link>
  )
}
