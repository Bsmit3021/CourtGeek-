'use client'

import Image from 'next/image'
import Link from 'next/link'
import { useEffect, useMemo, useState } from 'react'

import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { TeamLogo } from '@/components/primitives/TeamLogo'
// Types only. `allPlayersToday` reaches the artifact reader, which reaches
// node:fs — one value import from it would pull the filesystem into this
// client bundle. The prominence order is applied on the server instead.
import type { AllPlayersToday, SlatePlayer } from '@/lib/allPlayersToday'
import { PROPS, type PropKey } from '@/lib/propObservation'
import {
  EASTERN_TIME_ZONE,
  dashboardDays,
  easternClock,
  featuredTotals,
  publishedLabel,
  recentSeries,
  slateDay,
  tipoffLabel,
  type RecentSeries,
} from '@/lib/todayDashboard'
import { cn } from '@/lib/utils'

/**
 * The Today dashboard: the reference composition, carrying CourtGeek's own
 * published data and nothing else.
 *
 * **What the reference design has that this cannot.** The screenshot leads
 * with a cut-out photograph of a player and prints a "Rating: 10.0" beside
 * every name. CourtGeek's approved-image registry is empty, so no player
 * photograph is permitted for display and the hero carries type and a
 * halftone field instead of a person; and there is no published rating, so
 * each row shows the market line a book actually posted, or says plainly
 * that none is posted. Inventing either one would have matched the picture
 * and broken the product.
 *
 * **Everything numeric here is an observation.** The stat tiles are means of
 * published box scores, the bars are those same published values, and the
 * line is the consensus a book listed. None of it is a forecast: the
 * LightGBM panel that will carry projections is a later stage, and it will
 * stay visibly apart from these.
 */

const TZ = EASTERN_TIME_ZONE

export interface TodayDashboardProps {
  data: AllPlayersToday
  teamNames: Record<string, string>
  /** Published team marks by abbreviation; a missing one falls back to code. */
  teamLogos: Record<string, string | null>
  day: string
  /** The existing player/team search, rendered into the top bar. */
  search: React.ReactNode
}

export function TodayDashboard({ data, teamNames, teamLogos, day, search }: TodayDashboardProps) {
  const [stat, setStat] = useState<PropKey>('pts')
  const [selectedId, setSelectedId] = useState<string | null>(null)

  // Already in prominence order: `selectAllPlayersToday` sorts by rotation
  // tier, then production, then minutes, then name.
  const players = data.players
  const selected = players.find((p) => p.athleteId === selectedId) ?? players[0] ?? null
  const days = useMemo(() => dashboardDays(data.games, TZ), [data.games])

  return (
    <div className="-mt-2">
      <DashboardTopBar search={search} data={data} />

      <div className="grid grid-cols-1 items-start gap-5 md:grid-cols-[minmax(0,1fr)_240px] xl:grid-cols-[minmax(0,1fr)_295px] xl:gap-6 2xl:grid-cols-[minmax(0,1fr)_330px]">
        <div className="min-w-0">
          <DashboardHero games={data.games.length} day={day} />

          <div className="mt-[22px] grid grid-cols-1 gap-[19px] xl:grid-cols-[minmax(210px,0.88fr)_minmax(275px,1.12fr)]">
            <PlayerColumn
              players={players}
              teamNames={teamNames}
              stat={stat}
              onStat={setStat}
              selectedId={selected?.athleteId ?? null}
              onSelect={setSelectedId}
            />
            <FeaturedColumn player={selected} stat={stat} teamNames={teamNames} />
          </div>
        </div>

        <GamesColumn data={data} days={days} teamNames={teamNames} teamLogos={teamLogos} />
      </div>
    </div>
  )
}

/* ── Top bar ─────────────────────────────────────────────────────────── */

/**
 * Search, the slate clock, and the status area.
 *
 * The reference puts a bell and a profile picture at the right. CourtGeek
 * has no accounts and sends no notifications, so that corner carries the one
 * thing a reader here actually needs from it: when the lines and the box
 * scores behind this page were last published.
 */
function DashboardTopBar({ search, data }: { search: React.ReactNode; data: AllPlayersToday }) {
  // Client-only by construction: the first paint is the placeholder below on
  // both sides, and the real time only arrives in an effect. That is what
  // keeps a *moving* value out of the hydration comparison — but the
  // formatter is still the shared deterministic one, so the top bar never
  // grows a second way of writing a time.
  const [clock, setClock] = useState<string | null>(null)
  useEffect(() => {
    const tick = () => setClock(easternClock(new Date(), TZ))
    tick()
    const id = setInterval(tick, 30_000)
    return () => clearInterval(id)
  }, [])

  const published = data.oddsGeneratedAt ?? data.historyGeneratedAt
  // Rendered on the server and compared on the client, so it must not depend
  // on which ICU build either side is carrying. See `publishedLabel`.
  const publishedAt = published ? publishedLabel(published, TZ) : null
  return (
    <header className="mb-5 flex flex-wrap items-center gap-3 border-b border-[var(--border-color)] pb-4 sm:flex-nowrap sm:gap-[18px]">
      <div className="order-last w-full min-w-0 sm:order-none sm:w-auto sm:max-w-[420px] sm:flex-1">{search}</div>
      <div className="ml-auto flex items-center gap-2 sm:gap-3">
        <p className="inline-flex min-h-[38px] items-center gap-2 rounded-full border border-[var(--border-color)] bg-[var(--card-bg)] px-3.5">
          <span className="sr-only">Current Eastern time</span>
          <ClockGlyph />
          <span className="font-numeric text-sm text-[var(--text-primary)]">{clock ?? '--:--'}</span>
          <span className="text-[10px] uppercase tracking-wider text-[var(--text-tertiary)]">ET</span>
        </p>
        <p className="hidden min-h-[38px] items-center rounded-full border border-[var(--border-color)] bg-[var(--card-bg)] px-3.5 text-[11px] text-[var(--text-tertiary)] lg:inline-flex">
          {publishedAt ? `Data published ${publishedAt}` : 'No publication for this slate'}
        </p>
      </div>
    </header>
  )
}

function ClockGlyph() {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="var(--accent-brand)" strokeWidth={1.8} strokeLinecap="round"
      aria-hidden="true" focusable="false" className="h-4 w-4">
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7.5V12l3 1.8" />
    </svg>
  )
}

/* ── Hero ────────────────────────────────────────────────────────────── */

/**
 * The orange banner: type on the left, the four-player artwork on the right.
 *
 * **The artwork is a supplied brand asset, not an athlete headshot.** It does
 * not go through `athleteIdentity`/`permittedAthleteImage`, which gate
 * per-player photos keyed to an ESPN id and approved per display context —
 * that registry is still empty and every player avatar on this page is
 * initials. This is one banner image, recorded here as what it is:
 *
 *   provenance        generated prototype artwork, supplied by the owner
 *   commercial use    CLEARANCE PENDING — not licensed, not cleared
 *
 * It is marked that way deliberately. Do not add it to the athlete image
 * registry, do not describe it as licensed, and do not reuse it for a
 * player's portrait anywhere else.
 *
 * **The artwork can never cover the words.** The text sits in its own column
 * with `z-10`; the art is `z-0`, is `pointer-events-none` so it cannot
 * swallow the CTA, and appears only from `xl`. The breakpoint is 1280 and not
 * 768 because the hero's width is set by the dashboard grid, not the viewport:
 * the games column takes a fixed 240-295px, so at a 768 viewport this banner
 * is only 372px wide and the art and the words end up 1px apart. Below `xl`
 * the hero stays the type-only banner it was.
 */
function DashboardHero({ games, day }: { games: number; day: string }) {
  return (
    <section
      aria-labelledby="today-hero-title"
      className="relative isolate overflow-hidden rounded-lg px-5 py-6 sm:px-8 sm:py-8"
      style={{ background: 'linear-gradient(104deg, var(--accent-brand-deep) 0%, var(--accent-brand) 58%, #ff7a4e 100%)' }}
    >
      {/* Halftone field and the outlined disc, both drawn — the reference's
          screenshot is a design mock and is never shipped as an asset. */}
      <span aria-hidden="true" className="pointer-events-none absolute inset-y-0 right-0 -z-10 w-[46%]"
        style={{
          backgroundImage: 'radial-gradient(circle, rgba(10,8,8,0.42) 2.6px, transparent 3px)',
          backgroundSize: '15px 15px',
          maskImage: 'linear-gradient(to left, #000 10%, transparent 92%)',
          WebkitMaskImage: 'linear-gradient(to left, #000 10%, transparent 92%)',
        }} />
      <span aria-hidden="true"
        className="pointer-events-none absolute -right-[90px] -top-[120px] -z-10 h-[330px] w-[330px] rounded-full border border-white/30" />

      {/* Decorative: the players are named in the copy and in the slate below,
          so an alt text here would only repeat them to a screen reader.
          `cover` with a bottom-right origin crops the transparent left margin
          rather than the faces, and keeps the figures banner-height as the
          column narrows. `priority` because this is the page's LCP element. */}
      <div aria-hidden="true" className="pointer-events-none absolute inset-y-0 right-0 z-0 hidden w-[62%] xl:block">
        <Image
          src="/images/nba-hero-players.webp"
          alt=""
          fill
          priority
          sizes="(min-width: 1280px) 42vw, 0px"
          className="object-cover object-[right_bottom]"
        />
      </div>

      {/* Narrower than the art's inverse, so the gap is real rather than
          exact: the art is `cover`, so its left edge is opaque content, and
          widening the column instead of cropping further is what keeps all
          four faces whole. */}
      <div className="relative z-10 max-w-full xl:max-w-[34%]">
        <p className="text-[11px] font-semibold uppercase tracking-[0.18em] text-white/85">
          Player props, {games === 1 ? 'one game' : `${games} games`} today
        </p>
        <h1 id="today-hero-title" className="mt-1 text-5xl font-extrabold leading-[0.92] tracking-[-0.04em] text-white sm:text-6xl">
          NBA
        </h1>
        <p className="mt-3 max-w-[360px] text-xs leading-relaxed text-white/90">
          Every rostered player on tonight&apos;s slate, the points, rebound and
          assist lines books have actually posted, and how the last ten published
          games went.
        </p>
        <Link href={`/games?date=${day}`} prefetch={false}
          className="mt-4 inline-flex min-h-[38px] items-center gap-2 rounded-lg bg-[#171719] px-4 text-[11px] font-bold text-white transition-transform hover:-translate-y-[1px]">
          Scores &amp; matchups
          <span aria-hidden="true">→</span>
        </Link>
      </div>
    </section>
  )
}

/* ── Player column ───────────────────────────────────────────────────── */

function PlayerColumn({ players, teamNames, stat, onStat, selectedId, onSelect }: {
  players: SlatePlayer[]
  teamNames: Record<string, string>
  stat: PropKey
  onStat: (s: PropKey) => void
  selectedId: string | null
  onSelect: (id: string) => void
}) {
  return (
    <section aria-labelledby="today-players-heading" className="min-w-0">
      <div className="mb-3 flex items-end justify-between gap-3">
        <div>
          <h2 id="today-players-heading" className="text-base">Players today</h2>
          <p className="mt-0.5 text-[11px] text-[var(--text-tertiary)]">
            {players.length} on the slate, most-played first
          </p>
        </div>
      </div>

      <div role="group" aria-label="Market" className="mb-3 flex gap-1.5">
        {PROPS.map((prop) => (
          <button key={prop.key} type="button" onClick={() => onStat(prop.key)}
            aria-pressed={stat === prop.key}
            className={cn(
              'min-h-[33px] min-w-[57px] rounded-md border px-2.5 text-[11px] font-extrabold transition-colors',
              stat === prop.key
                ? 'border-[var(--selected-bg)] bg-[var(--selected-bg)] text-[var(--selected-text)]'
                : 'border-[var(--border-color)] bg-[var(--muted-bg)] text-[var(--text-tertiary)] hover:text-[var(--text-primary)]',
            )}>
            {prop.label}
          </button>
        ))}
      </div>

      {players.length === 0 ? (
        <p className="card p-4 text-xs text-[var(--text-tertiary)]">
          No rostered players are published for this slate.
        </p>
      ) : (
        <ul className="grid max-h-[460px] gap-2 overflow-y-auto pr-1">
          {players.slice(0, 40).map((player) => {
            const market = player.markets[stat]
            const active = player.athleteId === selectedId
            return (
              <li key={player.athleteId}>
                <button type="button" onClick={() => onSelect(player.athleteId)} aria-pressed={active}
                  className={cn(
                    'flex min-h-[72px] w-full items-center gap-2.5 rounded-md border px-3 py-2 text-left transition-colors',
                    active
                      ? 'border-[var(--accent-brand)] bg-[var(--card-hover)]'
                      : 'border-[var(--border-color)] bg-[var(--card-bg)] hover:border-[var(--border-hover)]',
                  )}>
                  <span className="shrink-0 rounded-full ring-2 ring-[var(--accent-brand)]">
                    <PlayerHeadshot identity={{ provider: 'espn', id: player.athleteId }} name={player.name} context="today-props" />
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate text-[13px] font-semibold text-[var(--text-primary)]">{player.name}</span>
                    <span className="truncate text-[10px] text-[var(--text-tertiary)]">
                      {teamNames[player.team] ?? player.team} {player.home ? 'vs' : '@'} {player.opponent}
                    </span>
                  </span>
                  <span className="shrink-0 text-right">
                    {market.line === null ? (
                      <span className="text-[10px] leading-tight text-[var(--text-tertiary)]">No line<br />posted</span>
                    ) : (
                      <>
                        <span className="block font-numeric text-sm font-bold text-[var(--accent-brand)]">{market.line.toFixed(1)}</span>
                        <span className="block text-[9px] text-[var(--text-tertiary)]">
                          {stat.toUpperCase()} · {market.books} {market.books === 1 ? 'book' : 'books'}
                        </span>
                      </>
                    )}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      )}
      {players.length > 40 && (
        <p className="mt-2 text-[10px] text-[var(--text-tertiary)]">
          Showing the 40 most-played. <Link href="/players" className="text-[var(--accent-info)] underline underline-offset-2">All players →</Link>
        </p>
      )}
    </section>
  )
}

/* ── Featured column ─────────────────────────────────────────────────── */

function FeaturedColumn({ player, stat, teamNames }: {
  player: SlatePlayer | null
  stat: PropKey
  teamNames: Record<string, string>
}) {
  if (!player) {
    return (
      <section aria-labelledby="today-featured-heading" className="min-w-0">
        <h2 id="today-featured-heading" className="mb-3 text-base">Recent form</h2>
        <p className="card p-4 text-xs text-[var(--text-tertiary)]">
          Nothing to show until a slate publishes.
        </p>
      </section>
    )
  }

  const totals = featuredTotals(player)
  const series = recentSeries(player.markets[stat])
  const label = PROPS.find((p) => p.key === stat)?.name ?? stat

  return (
    <section aria-labelledby="today-featured-heading" className="min-w-0">
      <h2 id="today-featured-heading" className="sr-only">Recent form for {player.name}</h2>

      <div className="mb-3 flex items-center gap-2.5">
        <span className="shrink-0 rounded-full ring-2 ring-[var(--accent-brand)]">
          <PlayerHeadshot identity={{ provider: 'espn', id: player.athleteId }} name={player.name} context="today-props" />
        </span>
        <span className="min-w-0">
          <Link href={`/players/espn/${player.athleteId}`} prefetch={false}
            className="block truncate text-sm font-semibold text-[var(--text-primary)] underline-offset-4 hover:underline">
            {player.name}
          </Link>
          <span className="block truncate text-[11px] text-[var(--text-tertiary)]">
            {player.position ? `${player.position} · ` : ''}
            {teamNames[player.team] ?? player.team} {player.home ? 'vs' : '@'} {player.opponent}
          </span>
        </span>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <StatTile label="PTS" value={totals.pts.mean} sample={totals.pts.sample} />
        <StatTile label="REB" value={totals.reb.mean} sample={totals.reb.sample} />
        <StatTile label="AST" value={totals.ast.mean} sample={totals.ast.sample} />
        <StatTile label="MIN" value={totals.minutes} sample={totals.games} />
      </div>
      <p className="mt-2 text-[10px] leading-relaxed text-[var(--text-tertiary)]">
        Averages of the player&apos;s published box scores over the last ten
        games. Observed results, not a projection.
      </p>

      <LineComparison series={series} label={label} />
      <RecentChart series={series} label={label} name={player.name} />
    </section>
  )
}

function StatTile({ label, value, sample }: { label: string; value: number | null; sample: number }) {
  return (
    <div className="rounded-md border border-[var(--border-color)] bg-[var(--card-bg)] px-3 py-2.5">
      <p className="text-[10px] uppercase tracking-wider text-[var(--text-tertiary)]">{label}</p>
      <p className="mt-0.5 font-numeric text-lg font-bold text-[var(--text-primary)]">
        {value === null ? '—' : value.toFixed(1)}
      </p>
      <p className="text-[9px] text-[var(--text-tertiary)]">
        {sample === 0 ? 'no games published' : `${sample} ${sample === 1 ? 'game' : 'games'}`}
      </p>
    </div>
  )
}

/** The posted line beside the observed average — two different things, said so. */
function LineComparison({ series, label }: { series: RecentSeries; label: string }) {
  return (
    <div className="my-2.5 flex items-center justify-between gap-3 rounded-md border border-[var(--border-color)] px-3 py-2.5 text-[11px]">
      <span className="text-[var(--text-tertiary)]">Posted {label.toLowerCase()} line</span>
      {series.line === null ? (
        <span className="text-[var(--text-tertiary)]">Not posted</span>
      ) : (
        <span className="font-numeric font-bold text-[var(--accent-brand)]">
          {series.line.toFixed(1)}
          <span className="ml-1.5 font-sans text-[10px] font-normal text-[var(--text-tertiary)]">
            {series.books} {series.books === 1 ? 'book' : 'books'}
          </span>
        </span>
      )}
    </div>
  )
}

/**
 * Recent published values as bars.
 *
 * ONE series, so there is no legend to carry identity and no second colour
 * to separate from — see `--viz-recent` in globals.css for the measurements
 * and for why the categorical lightness band does not apply to it. The peak
 * is the only direct label; a game the history does not publish is an empty
 * slot, never a zero-height bar that would read as a zero-point game. The
 * same numbers are available as a table for anyone the bars do not serve.
 */
function RecentChart({ series, label, name }: { series: RecentSeries; label: string; name: string }) {
  const max = series.peak ?? 0
  const published = series.values.filter((v): v is number => v !== null)

  return (
    <figure className="card mt-0.5 p-3.5">
      <figcaption className="flex items-start justify-between gap-2.5">
        <div>
          <h3 className="text-[13px] font-semibold text-[var(--text-primary)]">Recent {label.toLowerCase()}</h3>
          <p className="mt-0.5 text-[10px] text-[var(--text-tertiary)]">
            {series.sample === 0
              ? 'No published games in this window'
              : `Last ${series.values.length} games, oldest first · average ${series.mean?.toFixed(1)}`}
          </p>
        </div>
        {series.missing > 0 && (
          <p className="shrink-0 text-right text-[9px] leading-tight text-[var(--text-tertiary)]">
            {series.missing} not<br />published
          </p>
        )}
      </figcaption>

      {published.length === 0 ? (
        <p className="mt-4 text-[11px] text-[var(--text-tertiary)]">
          Nothing to chart: the published history has no {label.toLowerCase()} for this player yet.
        </p>
      ) : (
        <>
          <div className="relative mt-4 flex min-h-[142px] items-end gap-[5px]" role="presentation">
            {series.values.map((value, index) => {
              const height = value === null || max === 0 ? 0 : Math.max(6, (value / max) * 137)
              return (
                <div key={index} className="flex h-[137px] min-w-0 flex-1 flex-col justify-end">
                  {value === null ? (
                    <div className="h-[18px] rounded-t-[3px] border border-dashed border-[var(--border-color)]" />
                  ) : (
                    <>
                      {value === max && (
                        <span className="mb-1 text-center font-numeric text-[9px] font-bold text-[var(--text-secondary)]">
                          {value}
                        </span>
                      )}
                      <div className="rounded-t-[3px] bg-[var(--viz-recent)]" style={{ height: `${height}px` }} />
                    </>
                  )}
                </div>
              )
            })}
          </div>
          <details className="mt-3">
            <summary className="cursor-pointer text-[10px] text-[var(--accent-info)] underline underline-offset-2">
              Table view
            </summary>
            <table className="mt-2 w-full">
              <caption className="sr-only">{name}: published {label.toLowerCase()} by game, oldest first</caption>
              <thead>
                <tr><th scope="col">Game</th><th scope="col" className="numeric text-right">{label}</th></tr>
              </thead>
              <tbody>
                {series.values.map((value, index) => (
                  <tr key={index}>
                    <th scope="row" className="font-normal normal-case tracking-normal">{index + 1}</th>
                    <td className="numeric text-right">{value === null ? 'not published' : value}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </>
      )}
    </figure>
  )
}

/* ── Games column ────────────────────────────────────────────────────── */

function GamesColumn({ data, days, teamNames, teamLogos }: {
  data: AllPlayersToday
  days: ReturnType<typeof dashboardDays>
  teamNames: Record<string, string>
  teamLogos: Record<string, string | null>
}) {
  const [activeDay, setActiveDay] = useState<string | null>(null)
  const current = activeDay ?? days[0]?.day ?? null
  const games = data.games.filter((game) =>
    current === null || slateDay(game.commence, TZ) === current)

  return (
    <section aria-labelledby="today-games-heading" className="min-w-0">
      <div className="mb-3 flex items-center justify-between gap-2.5">
        <h2 id="today-games-heading" className="text-[13px] font-bold uppercase tracking-wider text-[var(--text-primary)]">
          Upcoming games
        </h2>
        <Link href="/games" prefetch={false} aria-label="All games"
          className="grid h-[29px] w-[29px] place-items-center rounded-full border border-[var(--border-color)] bg-[var(--muted-bg)] text-sm text-[var(--text-secondary)] transition-colors hover:text-[var(--text-primary)]">
          <span aria-hidden="true">›</span>
        </Link>
      </div>

      {/* The picker offers only days the build actually has a schedule for.
          With a single published day there is nothing to pick between, so it
          says which day this is instead of drawing a one-cell chooser. */}
      {days.length === 1 && (
        <p className="mb-3 rounded-sm bg-[var(--card-bg)] px-3 py-2 text-[11px] text-[var(--text-tertiary)]">
          <span className="font-numeric text-[var(--text-secondary)]">{days[0].weekday} {days[0].dayOfMonth}</span>
          {' · '}{days[0].games} {days[0].games === 1 ? 'game' : 'games'}
        </p>
      )}
      {days.length > 1 && (
        <div role="group" aria-label="Slate date" className="mb-3 grid grid-cols-7 gap-[3px]">
          {days.slice(0, 7).map((d) => {
            const active = d.day === current
            return (
              <button key={d.day} type="button" onClick={() => setActiveDay(d.day)} aria-pressed={active}
                className={cn(
                  'flex min-h-[54px] flex-col items-center justify-center rounded-sm text-[11px] transition-colors',
                  active
                    ? 'bg-[var(--selected-bg)] font-bold text-[var(--selected-text)]'
                    : 'bg-[var(--card-bg)] text-[var(--text-tertiary)] hover:text-[var(--text-primary)]',
                )}>
                <span className="text-[9px] uppercase">{d.weekday}</span>
                <span className="font-numeric text-sm">{d.dayOfMonth}</span>
              </button>
            )
          })}
        </div>
      )}

      {games.length === 0 ? (
        <p className="card p-4 text-xs text-[var(--text-tertiary)]">No games published for this date.</p>
      ) : (
        <ul className="flex flex-col gap-2.5">
          {games.map((game) => (
            <li key={game.gameId}>
              <Link href={`/games/${game.gameId}`} prefetch={false}
                className="block rounded-md border border-[var(--border-color)] bg-[var(--card-bg)] p-3 transition-colors hover:border-[var(--border-hover)]">
                <GameSide abbr={game.away} teamNames={teamNames} teamLogos={teamLogos} />
                <div className="my-1.5 flex items-center justify-between gap-2">
                  <span className="text-[10px] uppercase tracking-wider text-[var(--text-tertiary)]">at</span>
                  <span className="font-numeric text-[11px] font-bold text-[var(--accent-highlight)]">
                    {tipoffLabel(game.commence, TZ) ?? 'Time unavailable'}
                  </span>
                </div>
                <GameSide abbr={game.home} teamNames={teamNames} teamLogos={teamLogos} />
                {game.lines !== 'published' && (
                  <p className="mt-2 text-[9px] text-[var(--text-tertiary)]">{LINE_REASON[game.lines]}</p>
                )}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

const LINE_REASON: Record<string, string> = {
  not_posted: 'No lines posted for this game',
  tipped_before_fetch: 'Lines were no longer listed when odds were fetched',
  no_file: 'No odds file for this slate',
}

function GameSide({ abbr, teamNames, teamLogos }: {
  abbr: string
  teamNames: Record<string, string>
  teamLogos: Record<string, string | null>
}) {
  return (
    <span className="flex min-h-[29px] items-center gap-2">
      <TeamLogo logo={teamLogos[abbr] ?? null} abbreviation={abbr} name={teamNames[abbr] ?? abbr} size={27} />
      <span className="truncate text-[12px] font-semibold text-[var(--text-primary)]">
        {teamNames[abbr] ?? abbr}
      </span>
    </span>
  )
}
