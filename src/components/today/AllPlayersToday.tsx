'use client'

import Link from 'next/link'
import { useEffect, useMemo, useState } from 'react'

import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import type { AllPlayersToday as Data, GameLines, SlatePlayer, SlatePropMarket } from '@/lib/allPlayersToday'
import { getEspnInjuries, type InjuryEntry } from '@/lib/espn'
import { moneyline } from '@/lib/format'
import { PROPS, propResult, RESULT_FILL, type HitRate, type PropKey } from '@/lib/propObservation'

const STALE_AFTER_MS = 3 * 3_600_000
const PAGE = 24
const control = 'min-h-[44px] rounded-full border border-[var(--border-color)] bg-[var(--input-bg)] px-4 text-xs text-[var(--text-secondary)] hover:border-[var(--border-hover)]'
const clock = (iso: string) => new Date(iso).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York' }) + ' ET'
const NO_LINES: Record<Exclude<GameLines, 'published'>, string> = {
  not_posted: 'Sportsbooks have not posted lines for this game yet',
  tipped_before_fetch: 'Lines were not captured before tip-off',
  no_file: 'No sportsbook lines are published for this slate',
}
const time = (iso: string) => new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York' }) + ' ET'

type Availability = { status: 'loading' } | { status: 'unavailable' } | { status: 'available'; byTeam: Map<string, Map<string, InjuryEntry>>; fetchedAt: string }

/**
 * Every rostered player on the displayed slate, with the sportsbook line
 * actually published for this game and past-game hit counts against it.
 * Hit counts are history, not probabilities; a missing line stays missing.
 */
export function AllPlayersToday({ data, teamNames }: { data: Data; teamNames: Record<string, string> }) {
  const [query, setQuery] = useState('')
  const [game, setGame] = useState('')
  const [team, setTeam] = useState('')
  const [stat, setStat] = useState<PropKey>('pts')
  const [withLine, setWithLine] = useState(false)
  const [shown, setShown] = useState(PAGE)
  const [now, setNow] = useState<number | null>(null)
  const [availability, setAvailability] = useState<Availability>({ status: 'loading' })

  useEffect(() => setNow(Date.now()), [])
  // One request for the whole slate, made only when there are players to label.
  useEffect(() => {
    if (!data.players.length) return
    let live = true
    const names = Object.values(teamNames)
    getEspnInjuries(names).then((report) => {
      if (!live) return
      if (report.status !== 'available') return setAvailability({ status: 'unavailable' })
      const abbrByName = new Map(Object.entries(teamNames).map(([abbr, name]) => [name.toLowerCase(), abbr]))
      const byTeam = new Map(report.teams.map((t) => [abbrByName.get(t.displayName.toLowerCase()) ?? t.displayName,
        new Map(t.entries.map((e) => [e.player.toLowerCase(), e]))]))
      setAvailability({ status: 'available', byTeam, fetchedAt: new Date().toISOString() })
    }).catch(() => live && setAvailability({ status: 'unavailable' }))
    return () => { live = false }
  }, [data.players.length, teamNames])

  const teams = useMemo(() => Array.from(new Set(data.games.flatMap((g) => [g.away, g.home]))).sort(), [data.games])
  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    return data.players.filter((p) => (!q || p.name.toLowerCase().includes(q))
      && (!game || p.gameId === game) && (!team || p.team === team)
      && (!withLine || p.markets[stat].line !== null))
  }, [data.players, query, game, team, stat, withLine])
  useEffect(() => setShown(PAGE), [query, game, team, stat, withLine])

  const stale = now !== null && !!data.oddsGeneratedAt && now - Date.parse(data.oddsGeneratedAt) > STALE_AFTER_MS
  const label = PROPS.find((p) => p.key === stat)!.label
  const gameLines = useMemo(() => new Map(data.games.map((g) => [g.gameId, g.lines])), [data.games])

  return (
    <section id="all-players" aria-labelledby="all-players-title" className="min-w-0 scroll-mt-20">
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="all-players-title" className="text-sm">All Players Today</h2>
        <p className="font-numeric text-[10px] text-[var(--text-tertiary)]" data-all-players-stamp>
          {data.oddsGeneratedAt
            ? <span className={stale ? 'text-[var(--accent-warn)]' : undefined}>{stale ? 'Stale · ' : ''}Lines {time(data.oddsGeneratedAt)}</span>
            : 'No lines published for this slate'}
          {data.historyGeneratedAt ? <> · Player stats updated {time(data.historyGeneratedAt)}</> : null}
        </p>
      </div>

      {data.players.length ? <>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <label className="min-w-[180px] flex-1">
            <span className="sr-only">Search players</span>
            <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search players"
              className={`${control} w-full text-[var(--text-primary)]`} />
          </label>
          <label><span className="sr-only">Game</span>
            <select value={game} onChange={(e) => { setGame(e.target.value); setTeam('') }} className={control}>
              <option value="">All games</option>
              {data.games.map((g) => <option key={g.gameId} value={g.gameId}>{g.away} @ {g.home}</option>)}
            </select>
          </label>
          <label><span className="sr-only">Team</span>
            <select value={team} onChange={(e) => setTeam(e.target.value)} className={control}>
              <option value="">All teams</option>
              {teams.filter((t) => !game || data.games.some((g) => g.gameId === game && (g.home === t || g.away === t)))
                .map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </label>
        </div>
        <div className="mb-3 flex flex-wrap items-center gap-2">
          <div role="group" aria-label="Stat category" className="flex gap-1">
            {PROPS.map((p) => <button key={p.key} type="button" aria-pressed={stat === p.key} onClick={() => setStat(p.key)}
              className={`min-h-[44px] min-w-[52px] rounded-full border px-3 font-numeric text-xs ${stat === p.key ? 'is-selected' : 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]'}`}>{p.label}</button>)}
          </div>
          <label className="inline-flex min-h-[44px] items-center gap-2 text-xs text-[var(--text-secondary)]">
            <input type="checkbox" checked={withLine} onChange={(e) => setWithLine(e.target.checked)} /> With a {label} line
          </label>
          <span className="ml-auto font-numeric text-[11px] text-[var(--text-tertiary)]" role="status">{filtered.length} players</span>
        </div>

        {filtered.length ? (
          <ul className="grid gap-2 xl:grid-cols-2">
            {filtered.slice(0, shown).map((p) => <li key={p.athleteId}>
              <PlayerCard player={p} stat={stat} availability={availability} lines={gameLines.get(p.gameId) ?? 'not_posted'} />
            </li>)}
          </ul>
        ) : <p role="status" className="card p-4 text-sm text-[var(--text-secondary)]">No players match these filters.</p>}
        {filtered.length > shown ? (
          <button type="button" onClick={() => setShown((n) => n + PAGE)} className={`${control} mt-3 w-full`}>
            Show more ({filtered.length - shown} left)
          </button>
        ) : null}

        <details className="mt-2 text-xs text-[var(--text-secondary)]">
          <summary className="min-h-[44px] cursor-pointer py-3">About these numbers</summary>
          <p className="max-w-2xl pb-2 leading-relaxed">
            Players are ordered by recent role from published box scores (average minutes over the last 10 completed games,
            then points + rebounds + assists), never by odds or a model. Line: the one listed by the most sportsbooks for this
            game (ties: the lower line); the price shown is the most recently updated book at that line, and every book is on the
            player&apos;s page. Hit rates count the player&apos;s
            last 5 and 10 completed games against that line; a push is in the sample but is neither over nor under. They are
            past results, not probabilities, and CourtGeek publishes no model probability for player props. Status is
            ESPN&apos;s injury report{availability.status === 'available' ? `, fetched ${time(availability.fetchedAt)}` : ''}; a
            player not on it is shown as &ldquo;No injury listed&rdquo;, which does not confirm the player will play. A rostered
            player may not appear in the game. Players come from the ESPN
            roster{data.rosterRetrievedAt ? ` retrieved ${time(data.rosterRetrievedAt)}` : ''}.
          </p>
        </details>
      </> : <p role="status" className="card p-4 text-sm text-[var(--text-secondary)]">
        No players are available for this slate: the roster snapshot or schedule is not published.
      </p>}
    </section>
  )
}

function PlayerCard({ player, stat, availability, lines }: { player: SlatePlayer; stat: PropKey; availability: Availability; lines: GameLines }) {
  const m = player.markets[stat]
  const label = PROPS.find((p) => p.key === stat)!.label
  const anyLine = PROPS.some(({ key }) => player.markets[key].line !== null)
  return (
    <Link href={`/players/espn/${player.athleteId}?from=${player.gameId}#prop-observation`} prefetch={false}
      data-slate-player={player.athleteId}
      className="card flex min-w-0 items-center gap-3 p-3 transition-colors hover:border-[var(--border-hover)]">
      <PlayerHeadshot identity={{ provider: 'espn', id: player.athleteId }} name={player.name} context="today-props" />
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-medium text-[var(--text-primary)]">{player.name}</span>
        <span className="block truncate font-numeric text-[10px] text-[var(--text-tertiary)]">
          {player.team} {player.home ? 'vs' : '@'} {player.opponent}{player.position ? ` · ${player.position}` : ''} · <Status player={player} availability={availability} />
        </span>
        {anyLine
          ? PROPS.map(({ key, label: l }) => <Market key={key} m={player.markets[key]} label={l} selected={key === stat} />)
          : <span className="mt-1 block text-[11px] text-[var(--text-secondary)]" data-line="none" data-no-lines={lines}>
              {lines === 'published' ? 'No PTS, REB or AST line for this player' : NO_LINES[lines]}{player.gamesObserved ? '' : ' · no completed games'}
            </span>}
      </span>
      <Bars m={m} name={player.name} dates={player.dates} label={label} />
    </Link>
  )
}

function Status({ player, availability }: { player: SlatePlayer; availability: Availability }) {
  if (availability.status === 'loading') return <span>Status…</span>
  if (availability.status === 'unavailable') return <span title="ESPN injury report could not be loaded">Status unavailable</span>
  const entry = availability.byTeam.get(player.team)?.get(player.name.toLowerCase())
  return entry
    ? <span data-availability="listed" className="text-[var(--accent-warn)]" title={entry.detail ?? undefined}>{entry.status}</span>
    : <span data-availability="not-listed" title="Not on ESPN's injury report; this does not confirm the player will play">No injury listed</span>
}

function rate(h: HitRate | null, side: 'over' | 'under') {
  return h && h.sample ? `${h[side]}/${h.sample}` : '—'
}

function Market({ m, label, selected }: { m: SlatePropMarket; label: string; selected: boolean }) {
  if (m.line === null) {
    return <span className="mt-1 block font-numeric text-[11px] text-[var(--text-tertiary)]" data-market={label} data-line="none">
      {label} · no line
    </span>
  }
  return <span className={`mt-1 block font-numeric text-[11px] ${selected ? 'text-[var(--text-primary)]' : 'text-[var(--text-secondary)]'}`}
    data-market={label} data-line={m.line}>
    <span className="block truncate">
      {label} {m.line}
      {m.price ? <> · O {moneyline(m.price.over)} · U {moneyline(m.price.under)}
        <span className="text-[var(--text-tertiary)]" data-price-source> · {m.price.bookmaker}{m.price.lastUpdate ? ` ${clock(m.price.lastUpdate)}` : ''}</span></> : null}
      <span className="text-[var(--text-tertiary)]"> · {m.books} {m.books === 1 ? 'book' : 'books'}</span>
    </span>
    {selected ? <span className="block text-[10px] text-[var(--text-secondary)]" data-hit>
      L5 O {rate(m.l5, 'over')} U {rate(m.l5, 'under')} · L10 O {rate(m.l10, 'over')} U {rate(m.l10, 'under')}
    </span> : null}
  </span>
}

/** Recent games as thin bars; coloured against the line only when one is published. */
function Bars({ m, name, dates, label }: { m: SlatePropMarket; name: string; dates: string[]; label: string }) {
  const W = 72, H = 30
  const known = m.values.filter((v): v is number => v !== null)
  if (!known.length) return <span className="w-[72px] shrink-0 text-center font-numeric text-[10px] text-[var(--text-tertiary)]">No games</span>
  const max = Math.max(m.line ?? 0, ...known, 1) * 1.1
  const y = (v: number) => H - (v / max) * H
  const slot = W / Math.max(m.values.length, 1)
  return (
    <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} className="shrink-0" role="img"
      aria-label={`${name} last ${m.values.length} games, ${label}: ${m.values.map((v) => v ?? 'n/a').join(', ')}`}>
      {m.values.map((v, i) => {
        const fill = m.line === null ? 'var(--text-tertiary)' : RESULT_FILL[propResult(v, m.line)]
        return v !== null && v > 0
          ? <rect key={i} x={i * slot + slot * 0.2} y={y(v)} width={slot * 0.6} height={H - y(v)} rx={1.5} fill={fill} fillOpacity={0.6}>
              <title>{`${dates[i]?.slice(5, 10)}: ${v}`}</title>
            </rect>
          : <rect key={i} x={i * slot + slot * 0.2} y={H - 1} width={slot * 0.6} height={1} fill="var(--border-color)" />
      })}
      {m.line !== null ? <line x1={0} x2={W} y1={y(m.line)} y2={y(m.line)} stroke="var(--text-secondary)" strokeDasharray="2 2" /> : null}
    </svg>
  )
}
