'use client'

import Link from 'next/link'
import { useMemo, useState } from 'react'

import { ActionPill } from '@/components/forecast/ActionPill'
import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { barColor } from '@/lib/barColor'
import type { AllPlayersToday, SlatePlayer } from '@/lib/allPlayersToday'
import {
  evaluateSignal, historyPhrase, publishedAverage,
  type ForecastSignal, type ProjectionLookup,
} from '@/lib/forecastSignal'
import { PROPS, type PropKey } from '@/lib/propObservation'
import { publishedLabel, tipoffLabel } from '@/lib/todayDashboard'
import { cn } from '@/lib/utils'

/**
 * The forecast board: one row per player per market, each ending in an
 * Action Pill, each expanding to the evidence behind it.
 *
 * **It shows no model output.** Not because the page cannot, but because the
 * only published projections are `RESEARCH_ONLY` with verdict `8D.1
 * INCONCLUSIVE`, and their route is password-gated precisely because
 * publication rights are not cleared. Rendering them here, on a public page,
 * would walk around that gate. So `projectionFor` is empty, every pill
 * resolves to "No projection published", and the panel underneath shows what
 * IS public and real: the posted line, the last ten published games, their
 * average, and how often they cleared that exact line.
 *
 * The hit rate is phrased as a count ("8 of 10 cleared 27.5") everywhere it
 * appears. It is a fact about completed games, not a chance of the next one.
 */

const PAGE = 30

export function ForecastBoard({ data, teamNames, day, projectionFor }: {
  data: AllPlayersToday
  teamNames: Record<string, string>
  day: string
  /** Validated calibrated projections. Empty until the backend publishes. */
  projectionFor?: ProjectionLookup
}) {
  const [stat, setStat] = useState<PropKey>('pts')
  const [query, setQuery] = useState('')
  const [game, setGame] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const [shown, setShown] = useState(PAGE)

  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    return data.players
      .filter((p) => (!game || p.gameId === game) && (!q || p.name.toLowerCase().includes(q)))
      .map((player) => ({ player, signal: evaluateSignal(player, stat, projectionFor) }))
  }, [data.players, game, query, stat, projectionFor])

  const games = useMemo(
    () => data.games.map((g) => ({ id: g.gameId, label: `${g.away} @ ${g.home}` })),
    [data.games],
  )

  const withCall = rows.filter((r) => r.signal.direction === 'over' || r.signal.direction === 'under').length
  const published = data.oddsGeneratedAt ?? data.historyGeneratedAt

  return (
    <div>
      <header className="mb-5">
        <p className="eyebrow">Forecast</p>
        <h1 className="mt-1 text-2xl">Player projections</h1>
        <p className="mt-2 max-w-2xl text-sm leading-relaxed text-[var(--text-secondary)]">
          Every rostered player on the {day} slate, the points, rebound and assist
          lines books have posted, and how the last ten published games went
          against each one.
        </p>
      </header>

      <ForecastStatus total={rows.length} withCall={withCall} published={published} />

      <div className="mb-4 flex flex-wrap items-center gap-2">
        <label className="min-w-[180px] flex-1">
          <span className="sr-only">Search players</span>
          <input
            type="search" value={query} onChange={(e) => { setQuery(e.target.value); setShown(PAGE) }}
            placeholder="Search players"
            className="min-h-[44px] w-full rounded-full border border-[var(--border-color)] bg-[var(--input-bg)] px-4 text-xs text-[var(--text-primary)] hover:border-[var(--border-hover)]"
          />
        </label>
        <label>
          <span className="sr-only">Game</span>
          <select value={game} onChange={(e) => { setGame(e.target.value); setShown(PAGE) }}
            className="min-h-[44px] rounded-full border border-[var(--border-color)] bg-[var(--input-bg)] px-4 text-xs text-[var(--text-secondary)] hover:border-[var(--border-hover)]">
            <option value="">All games</option>
            {games.map((g) => <option key={g.id} value={g.id}>{g.label}</option>)}
          </select>
        </label>
      </div>

      <div role="group" aria-label="Stat market" className="mb-4 flex gap-1.5">
        {PROPS.map((prop) => (
          <button key={prop.key} type="button" onClick={() => { setStat(prop.key); setOpen(null) }}
            aria-pressed={stat === prop.key}
            className={cn(
              'min-h-[38px] min-w-[64px] rounded-md border px-3 text-[11px] font-extrabold transition-colors',
              stat === prop.key
                ? 'border-[var(--selected-border)] bg-[var(--selected-bg)] text-[var(--selected-text)]'
                : 'border-[var(--border-color)] bg-[var(--muted-bg)] text-[var(--text-tertiary)] hover:text-[var(--text-primary)]',
            )}>
            {prop.label}
          </button>
        ))}
      </div>

      {rows.length === 0 ? (
        <p className="card p-4 text-sm text-[var(--text-tertiary)]">
          No players match this filter on the published slate.
        </p>
      ) : (
        <>
          <ul className="flex flex-col gap-2" data-forecast-rows>
            {rows.slice(0, shown).map(({ player, signal }) => (
              <ForecastRow
                key={player.athleteId}
                player={player} signal={signal} stat={stat}
                teamNames={teamNames}
                expanded={open === player.athleteId}
                onToggle={() => setOpen(open === player.athleteId ? null : player.athleteId)}
              />
            ))}
          </ul>
          {shown < rows.length && (
            <button type="button" onClick={() => setShown(shown + PAGE)}
              className="mt-3 min-h-[44px] rounded-full border border-[var(--border-color)] px-5 text-xs text-[var(--text-secondary)] hover:border-[var(--border-hover)]">
              Show more ({rows.length - shown} left)
            </button>
          )}
        </>
      )}
    </div>
  )
}

/** Says plainly how many rows can carry a call, and why the rest cannot. */
function ForecastStatus({ total, withCall, published }: {
  total: number; withCall: number; published: string | null
}) {
  if (withCall > 0) return null
  return (
    <section role="status" aria-labelledby="forecast-status" className="card mb-4 p-4">
      <p className="eyebrow">Model status</p>
      <h2 id="forecast-status" className="mt-1 text-sm">No validated projections are published</h2>
      <p className="mt-2 text-sm leading-relaxed text-[var(--text-secondary)]">
        None of the {total} rows below can state an over or under. The published
        player model is marked research-only and its last evaluation returned
        inconclusive, so it claims no calibrated probability — and a direction
        without one would be a guess with a number on it.
      </p>
      <p className="mt-2 text-sm leading-relaxed text-[var(--text-secondary)]">
        What each row does show is published and checkable: the line books
        actually posted, the player&apos;s last ten completed games, and how
        many of them cleared that line.
      </p>
      {published && (
        <p className="mt-2 font-numeric text-[11px] text-[var(--text-tertiary)]">
          Lines and box scores published {publishedLabel(published)}
        </p>
      )}
    </section>
  )
}

function ForecastRow({ player, signal, stat, teamNames, expanded, onToggle }: {
  player: SlatePlayer
  signal: ForecastSignal
  stat: PropKey
  teamNames: Record<string, string>
  expanded: boolean
  onToggle: () => void
}) {
  const panelId = `forecast-detail-${player.athleteId}`
  return (
    <li className="card p-3">
      <div className="flex flex-wrap items-center gap-3 sm:flex-nowrap">
        <span className="shrink-0 rounded-full ring-1 ring-[var(--border-color)]">
          <PlayerHeadshot identity={{ provider: 'espn', id: player.athleteId }} name={player.name} context="today-props" />
        </span>
        <span className="flex min-w-0 flex-1 flex-col">
          <Link href={`/players/espn/${player.athleteId}`} prefetch={false}
            className="truncate text-sm font-semibold text-[var(--text-primary)] underline-offset-4 hover:underline">
            {player.name}
          </Link>
          <span className="truncate text-[11px] text-[var(--text-tertiary)]">
            {teamNames[player.team] ?? player.team} {player.home ? 'vs' : '@'} {player.opponent}
            {tipoffLabel(player.commence) ? ` · ${tipoffLabel(player.commence)}` : ''}
          </span>
        </span>
        <ActionPill signal={signal} stat={stat} expanded={expanded} onToggle={onToggle} controls={panelId} />
      </div>
      {expanded && <ForecastDetail id={panelId} player={player} signal={signal} stat={stat} />}
    </li>
  )
}

function ForecastDetail({ id, player, signal, stat }: {
  id: string; player: SlatePlayer; signal: ForecastSignal; stat: PropKey
}) {
  const label = PROPS.find((p) => p.key === stat)?.name ?? stat
  const average = publishedAverage(signal.values)
  const phrase = historyPhrase(signal.history, signal.threshold)
  const published = signal.values.filter((v): v is number => v !== null)
  const peak = published.length ? Math.max(...published) : 0

  return (
    <div id={id} className="mt-3 border-t border-[var(--border-color)] pt-3">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Fact term="Projected" value="—" note="not published" />
        <Fact term={`${label} average`} value={average === null ? '—' : average.toFixed(1)}
          note={`last ${signal.values.length} published`} />
        <Fact term="Evaluated line" value={signal.threshold === null ? '—' : signal.threshold.toFixed(1)}
          note={signal.threshold === null ? 'none posted' : `${signal.books} ${signal.books === 1 ? 'book' : 'books'}`} />
        <Fact term="Cleared it" value={phrase ? `${signal.history?.over}/${signal.history?.sample}` : '—'}
          note={phrase ? 'completed games' : 'no sample'} />
      </dl>

      {published.length > 0 && (
        <figure className="mt-3">
          <figcaption className="text-[11px] text-[var(--text-tertiary)]">
            Last {signal.values.length} games, oldest first
            {phrase ? ` · ${phrase}` : ''}
          </figcaption>
          <div className="mt-2 flex min-h-[64px] items-end gap-[3px]" role="presentation">
            {signal.values.map((value, i) => (
              <div key={i} className="flex h-[60px] min-w-0 flex-1 flex-col justify-end">
                {value === null
                  ? <div className="h-[10px] rounded-t-[2px] border border-dashed border-[var(--border-color)]" />
                  : <div className="rounded-t-[2px]"
                      style={{ height: `${peak ? Math.max(4, (value / peak) * 58) : 4}px`, background: barColor(value, peak) }} />}
              </div>
            ))}
          </div>
          <table className="mt-3 w-full">
            <caption className="sr-only">{player.name}: published {label.toLowerCase()} by game, oldest first</caption>
            <thead><tr><th scope="col">Game</th><th scope="col" className="numeric text-right">{label}</th></tr></thead>
            <tbody>
              {signal.values.map((value, i) => (
                <tr key={i}>
                  <th scope="row" className="font-normal normal-case tracking-normal">{i + 1}</th>
                  <td className="numeric text-right">{value === null ? 'not published' : value}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </figure>
      )}

      <p className="mt-3 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        Counts of completed games, not a probability of the next one.
      </p>
    </div>
  )
}

function Fact({ term, value, note }: { term: string; value: string; note: string }) {
  return (
    <div>
      <dt className="text-[10px] uppercase tracking-wider text-[var(--text-tertiary)]">{term}</dt>
      <dd className="mt-0.5 font-numeric text-base font-bold text-[var(--text-primary)]">{value}</dd>
      <dd className="text-[10px] text-[var(--text-tertiary)]">{note}</dd>
    </div>
  )
}
