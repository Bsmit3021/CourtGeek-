'use client'

import Link from 'next/link'
import { useState } from 'react'

import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
// Types only. `allPlayersToday` reaches the artifact reader, which reaches
// node:fs — one value import from it would pull the filesystem into this
// client bundle. The prominence order is applied on the server instead.
import type { AllPlayersToday, SlatePlayer } from '@/lib/allPlayersToday'
import { PROPS, type PropKey } from '@/lib/propObservation'
import {
  featuredTotals,
  publishedLabel,
  recentSeries,
  type RecentSeries,
} from '@/lib/todayDashboard'
import { cn } from '@/lib/utils'

/**
 * Today's player panel, below the games: the players on one slate date and one
 * player's recent form.
 *
 * **Everything numeric here is an observation.** The stat tiles are means of
 * published box scores, the bars are those same published values, and the
 * line is the consensus a book listed. None of it is a forecast.
 *
 * **No photographs.** Player photographs go through
 * `athleteIdentity`/`permittedAthleteImage`, keyed to an ESPN id and approved
 * per display context; that registry is empty, which is why every avatar here
 * is initials.
 */
export function TodayPlayers({ data, teamNames, total = data.players.length }: {
  /** The players listed here, already carrying their recent history. */
  data: AllPlayersToday
  teamNames: Record<string, string>
  /** Everyone on the date, which may exceed those listed. */
  total?: number
}) {
  const [stat, setStat] = useState<PropKey>('pts')
  const [selectedId, setSelectedId] = useState<string | null>(null)

  // Already in prominence order: `selectAllPlayersToday` sorts by rotation
  // tier, then production, then minutes, then name.
  const players = data.players
  const selected = players.find((p) => p.athleteId === selectedId) ?? players[0] ?? null
  const published = data.oddsGeneratedAt ?? data.historyGeneratedAt
  // Rendered on the server and compared on the client, so it must not depend
  // on which ICU build either side is carrying. See `publishedLabel`.
  const publishedAt = published ? publishedLabel(published) : null

  return (
    <div data-today-players className="min-w-0">
      {/* Two columns only where each gets 260px: the space here depends on the
          standings panel and the sidebar, not on the viewport alone. */}
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,260px),1fr))] gap-4">
        <PlayerColumn
          total={total}
          players={players}
          teamNames={teamNames}
          stat={stat}
          onStat={setStat}
          selectedId={selected?.athleteId ?? null}
          onSelect={setSelectedId}
        />
        <FeaturedColumn player={selected} stat={stat} teamNames={teamNames} />
      </div>
      <p className="mt-2 text-[11px] text-[var(--text-tertiary)]">
        {publishedAt ? `Player data published ${publishedAt}` : 'No player publication for this slate'}
      </p>
    </div>
  )
}

/* ── Player column ───────────────────────────────────────────────────── */

function PlayerColumn({ players, total, teamNames, stat, onStat, selectedId, onSelect }: {
  players: SlatePlayer[]
  total: number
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
          <h2 id="today-players-heading" className="text-base">Players</h2>
          <p className="mt-0.5 text-[11px] text-[var(--text-tertiary)]">
            {total} on this date, most-played first
          </p>
        </div>
      </div>

      <div role="group" aria-label="Statistic and line" className="mb-3 flex gap-1.5">
        {PROPS.map((prop) => (
          <button key={prop.key} type="button" onClick={() => onStat(prop.key)}
            aria-pressed={stat === prop.key}
            className={cn(
              'min-h-[44px] min-w-[57px] rounded-md border px-2.5 text-[11px] font-semibold transition-colors',
              stat === prop.key
                ? 'border-[var(--selected-border)] bg-[var(--selected-bg)] text-[var(--selected-text)]'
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
        <ul className="grid max-h-[460px] grid-cols-1 gap-2 overflow-y-auto pr-1">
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
                  <span className="shrink-0 rounded-full ring-1 ring-[var(--border-color)]">
                    <PlayerHeadshot identity={{ provider: 'espn', id: player.athleteId }} name={player.name} context="today-props" />
                  </span>
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="break-words text-[13px] font-semibold leading-snug text-[var(--text-primary)]">{player.name}</span>
                    <span className="break-words text-[10px] leading-snug text-[var(--text-tertiary)]">
                      {teamNames[player.team] ?? player.team} {player.home ? 'vs' : '@'} {player.opponent}
                    </span>
                  </span>
                  <span className="shrink-0 text-right">
                    {market.line === null ? (
                      <span className="text-[10px] leading-tight text-[var(--text-tertiary)]">No line<br />posted</span>
                    ) : (
                      // Secondary: a posted line, quieter than the player.
                      <>
                        <span className="block font-numeric text-[11px] text-[var(--text-secondary)]">Line {market.line.toFixed(1)}</span>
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
      {total > players.length && (
        <p className="mt-2 text-[10px] text-[var(--text-tertiary)]">
          Showing the {players.length} most-played. <Link prefetch={false} href="/players" className="text-[var(--accent-info)] underline underline-offset-2">All players →</Link>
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
        <span className="shrink-0 rounded-full ring-1 ring-[var(--border-color)]">
          <PlayerHeadshot identity={{ provider: 'espn', id: player.athleteId }} name={player.name} context="today-props" />
        </span>
        <span className="min-w-0">
          <Link href={`/players/espn/${player.athleteId}`} prefetch={false}
            className="block min-h-[24px] break-words py-0.5 text-sm font-semibold text-[var(--text-primary)] underline-offset-4 hover:underline">
            {player.name}
          </Link>
          <span className="block break-words text-[11px] text-[var(--text-tertiary)]">
            {player.position ? `${player.position} · ` : ''}
            {teamNames[player.team] ?? player.team} {player.home ? 'vs' : '@'} {player.opponent}
          </span>
        </span>
      </div>

      <div className="tiles [--cols:2] [--gap:0.5rem]">
        <StatTile label="PTS" value={totals.pts.mean} sample={totals.pts.sample} />
        <StatTile label="REB" value={totals.reb.mean} sample={totals.reb.sample} />
        <StatTile label="AST" value={totals.ast.mean} sample={totals.ast.sample} />
        <StatTile label="MIN" value={totals.minutes} sample={totals.games} />
      </div>
      <p className="mt-2 text-[10px] leading-relaxed text-[var(--text-tertiary)]">
        Averages over the player&apos;s last 20 completed appearances, or all of
        them where there are fewer. Observed results, not a projection.
      </p>

      <RecentChart series={series} label={label} name={player.name} />
      <LineComparison series={series} label={label} />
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
      <span className="text-[var(--text-tertiary)]">Sportsbook {label.toLowerCase()} line, separate from results</span>
      {series.line === null ? (
        <span className="text-[var(--text-tertiary)]">Not posted</span>
      ) : (
        <span className="whitespace-nowrap font-numeric text-[var(--text-secondary)]">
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
              : `Latest ${series.values.length} ${series.values.length === 1 ? 'appearance' : 'appearances'}, oldest first · average ${series.mean?.toFixed(1)}`}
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
          <div className="relative mt-4 flex min-h-[142px] items-end gap-[2px]" role="presentation">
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
          <details className="mt-1">
            <summary className="min-h-[44px] cursor-pointer py-3 text-[11px] text-[var(--accent-info)] underline underline-offset-2">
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
