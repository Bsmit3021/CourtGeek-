'use client'

import { useEffect, useMemo, useState } from 'react'

import { check, choice, control, more } from '@/components/predictions/controls'
import { FilterToggle } from '@/components/predictions/FilterToggle'
import { Disclosure } from '@/components/primitives/Disclosure'
import { etStamp } from '@/components/predictions/format'
import { ProjectionCards } from '@/components/predictions/ProjectionCards'
import { hasNoEstimate, hasRanges, ProjectionConditions, type ProjectionRow, type ProjectionSortKey } from '@/components/predictions/ProjectionTable'
import { LATE, PREGAME, type PublicForecast } from '@/lib/betaForecastSchema'
import { PROJECTION_TIMING, PROJECTION_STALE_AFTER_MS } from '@/lib/playerProjection'
import { confirmedUnavailable, postponedProjectionGame, todaysProjectionGames } from '@/lib/projectionAvailability'
import { useProjectionAvailability } from './useProjectionAvailability'

const PAGE = 40
const SORTS: Array<{ key: ProjectionSortKey; label: string }> = [
  { key: 'pts', label: 'Points' }, { key: 'reb', label: 'Rebounds' }, { key: 'ast', label: 'Assists' },
  { key: 'min', label: 'Expected minutes' }, { key: 'part', label: 'Chance of playing' }, { key: 'name', label: 'Name' },
]
const natural = (key: ProjectionSortKey) => ({ key, descending: key !== 'name' })
const direction = ({ key, descending }: { key: ProjectionSortKey; descending: boolean }) =>
  key === 'name' ? (descending ? 'Z to A' : 'A to Z') : descending ? 'highest first' : 'lowest first'

const value = ({ player }: ProjectionRow, key: Exclude<ProjectionSortKey, 'name'>) =>
  key === 'part' ? player.participation : key === 'min' ? player.minutes.value : player.stats[key].value

/** A player with no value sorts last in either direction; ties go by name. */
export function sortRows(rows: ProjectionRow[], { key, descending }: { key: ProjectionSortKey; descending: boolean }): ProjectionRow[] {
  const byName = (a: ProjectionRow, b: ProjectionRow) => a.player.name.localeCompare(b.player.name)
  return [...rows].sort((a, b) => {
    if (key === 'name') return descending ? -byName(a, b) : byName(a, b)
    const x = value(a, key), y = value(b, key)
    if (x === null || y === null) return x === y ? byName(a, b) : x === null ? 1 : -1
    return (descending ? y - x : x - y) || byName(a, b)
  })
}

/** Search, filter and sort over the published player estimates. */
export function PlayerPanel({ forecast, now, initialGame = '' }: {
  forecast: PublicForecast
  now: number | null
  initialGame?: string
}) {
  const today = useMemo(() => todaysProjectionGames(forecast.games, now), [forecast, now])
  const availability = useProjectionAvailability(today)
  const eligible = useMemo(() => today.filter(g => !postponedProjectionGame(g, availability.scores)), [today, availability.scores])
  const counts = useMemo(() => ({
    pregame: eligible.filter((g) => g.timing.mode === PREGAME).length,
    late: eligible.filter((g) => g.timing.mode === LATE).length,
  }), [eligible])
  const [kindChoice, setKind] = useState<typeof PREGAME | typeof LATE | null>(null)
  const kind = kindChoice ?? (counts.pregame || !counts.late ? PREGAME : LATE)
  const [query, setQuery] = useState('')
  const [game, setGame] = useState(initialGame)
  const [team, setTeam] = useState('')
  const [sort, setSort] = useState(natural('pts'))
  const [startedChoice, setStarted] = useState<boolean | null>(null)
  const [empties, setEmpties] = useState(false)
  const [shown, setShown] = useState(PAGE)
  const [filters, setFilters] = useState(false)
  useEffect(() => setGame(initialGame), [initialGame])
  // A game reached by link must be visible, not a hidden filter.
  useEffect(() => { if (initialGame) setFilters(true) }, [initialGame])

  const ofKind = useMemo(() => eligible.filter((g) => g.timing.mode === kind), [eligible, kind])
  const started = now === null ? [] : ofKind.filter((g) => Date.parse(g.tipoff_utc) <= now)
  // Started games are shown only on request: the checkbox, the after-tip-off view, or a link to that game.
  const includeStarted = startedChoice ?? (kindChoice === LATE || started.some((g) => g.game_id === game))
  const allStarted = started.length > 0 && started.length === ofKind.length
  const withheld = allStarted && !includeStarted
  // With no clock, no game can be called upcoming, so none is listed yet.
  const games = useMemo(
    () => (now === null ? [] : ofKind.filter((g) => includeStarted || Date.parse(g.tipoff_utc) > now)),
    [ofKind, now, includeStarted],
  )
  const chosen = games.some((g) => g.game_id === game) ? game : ''
  const teams = useMemo(() => Array.from(new Set(games.filter((g) => !chosen || g.game_id === chosen).flatMap((g) => [g.away, g.home]))).sort(), [games, chosen])
  const side = teams.includes(team) ? team : ''

  const matching = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!availability.checked) return []
    return games.filter((g) => !chosen || g.game_id === chosen).flatMap((g) => g.players
      .filter((p) => !confirmedUnavailable(p, g, availability.report) && (!side || p.team === side) && (!q || p.name.toLowerCase().includes(q)))
      .map((player) => ({ player, game: g })))
  }, [games, chosen, side, query, availability.checked, availability.report])
  const empty = matching.filter((r) => hasNoEstimate(r.player)).length
  const rows = useMemo(() => sortRows(matching.filter((r) => empties || !hasNoEstimate(r.player)), sort), [matching, empties, sort])
  useEffect(() => setShown(PAGE), [kind, query, chosen, side, sort, empties, includeStarted])

  const ranges = useMemo(() => hasRanges(forecast.games.flatMap((g) => g.players)), [forecast])
  const outdated = now !== null && now - Date.parse(forecast.generated_at_utc) > PROJECTION_STALE_AFTER_MS
  const clear = () => { setQuery(''); setGame(''); setTeam('') }

  return (
    <section aria-labelledby="player-projections-title">
      <h2 id="player-projections-title" className="sr-only">Player projections</h2>
      <p className="mb-2 font-numeric text-[11px] text-[var(--text-tertiary)]" data-testid="updated">
        Last published {etStamp(forecast.generated_at_utc)}
      </p>
      {outdated ? (
        <p role="status" data-stale="publication" className="mb-2 text-xs text-[var(--accent-warn)]">
          This publication is more than 36 hours old and may be out of date.
        </p>
      ) : null}
      {availability.unavailable ? <p role="status" className="mb-2 text-xs text-[var(--accent-warn)]">ESPN availability could not be fully refreshed. Unconfirmed absences may still be listed.</p> : null}
      {allStarted ? (
        <p role="status" data-stale="started" className="mb-2 text-xs text-[var(--accent-warn)]">
          Every listed game has tipped off. {includeStarted ? 'These are saved estimates, not upcoming or live figures.' : 'Saved estimates are hidden until you ask for them.'}
        </p>
      ) : null}

      {counts.pregame && counts.late ? (
        <div role="group" aria-label="When issued" className="mb-2 flex flex-wrap gap-1">
          {([[PREGAME, `Issued before tip-off (${counts.pregame} ${counts.pregame === 1 ? 'game' : 'games'})`, 'kind-pregame'],
            [LATE, `Issued after tip-off (${counts.late})`, 'kind-late']] as const).map(([k, text, id]) => (
            <button key={k} type="button" data-testid={id} aria-pressed={kind === k} className={choice(kind === k)}
              onClick={() => { setKind(k); setGame(''); setTeam('') }}>{text}</button>
          ))}
        </div>
      ) : null}
      {kind === LATE && counts.late ? (
        <p role="note" data-testid="late-note" className="mb-2 text-xs text-[var(--accent-warn)]">
          Issued after tip-off using earlier data only. These are not pre-game predictions.
        </p>
      ) : null}

      <div className="flex flex-wrap gap-2">
        <label className="min-w-0 flex-1 basis-[12rem]"><span className="sr-only">Search players</span>
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search players" className={control} />
        </label>
        <div className="flex min-w-0 flex-1 basis-[12rem] gap-2 sm:flex-none">
          <label className="min-w-0 flex-1 sm:w-48 sm:flex-none"><span className="sr-only">Sort by</span>
            <select value={sort.key} onChange={(e) => setSort(natural(e.target.value as ProjectionSortKey))} className={control}>
              {SORTS.map((s) => <option key={s.key} value={s.key}>Sort: {s.label}</option>)}
            </select>
          </label>
          <button type="button" data-testid="sort-direction" onClick={() => setSort((s) => ({ ...s, descending: !s.descending }))}
            aria-label={`Reverse order, now ${direction(sort)}`} title={`Reverse order, now ${direction(sort)}`}
            className="min-h-[44px] w-11 shrink-0 rounded-md border border-[var(--border-color)] text-sm text-[var(--text-primary)] hover:border-[var(--border-hover)]">
            <span aria-hidden="true">{sort.descending ? '↓' : '↑'}</span>
          </button>
          <FilterToggle open={filters} active={(chosen ? 1 : 0) + (side ? 1 : 0)} controls="player-filters" onToggle={() => setFilters((v) => !v)} />
        </div>
      </div>
      <div id="player-filters" hidden={!filters} className="mt-2">
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="min-w-0"><span className="sr-only">Game</span>
            <select value={chosen} onChange={(e) => { setGame(e.target.value); setTeam('') }} className={control}>
              <option value="">All games</option>
              {games.map((g) => <option key={g.game_id} value={g.game_id}>{g.fixture} · {etStamp(g.tipoff_utc)}</option>)}
            </select>
          </label>
          <label className="min-w-0"><span className="sr-only">Team</span>
            <select value={side} onChange={(e) => setTeam(e.target.value)} className={control}>
              <option value="">All teams</option>
              {teams.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </label>
        </div>
      </div>
      <div className="mb-1 flex flex-wrap items-center gap-x-4">
        {started.length ? (
          <label className={check}>
            <input type="checkbox" checked={includeStarted} onChange={(e) => setStarted(e.target.checked)} />
            Show saved estimates for started games ({started.length})
          </label>
        ) : null}
        {empty ? (
          <label className={check}>
            <input type="checkbox" checked={empties} onChange={(e) => setEmpties(e.target.checked)} />
            Include players with no estimate ({empty})
          </label>
        ) : null}
        <span role="status" className="ml-auto flex min-h-[44px] items-center font-numeric text-[11px] text-[var(--text-tertiary)]">
          {now === null ? '' : `${rows.length} ${rows.length === 1 ? 'player' : 'players'}`}
        </span>
      </div>

      {now === null ? (
        <p role="status" data-pending className="card min-h-[60vh] p-4 text-sm text-[var(--text-secondary)]">Checking tip-off times…</p>
      ) : !availability.checked ? (
        <p role="status" className="card p-4 text-sm text-[var(--text-secondary)]">Checking player availability…</p>
      ) : rows.length ? (
        <ProjectionCards rows={rows.slice(0, shown)} label="Published player estimates" now={now} />
      ) : (
        <div className="card p-4">
          <p data-testid="empty" className="text-sm text-[var(--text-secondary)]">
            {!forecast.games.length ? `No games are listed in this publication. ${PROJECTION_TIMING}`
              : !today.length ? 'No player projections are published for the current NBA slate.'
              : !eligible.length ? 'No current-slate games are available.'
              : withheld ? `No upcoming game has player estimates right now. ${PROJECTION_TIMING}`
                : 'No estimates match these filters.'}
          </p>
          {withheld ? (
            <button type="button" onClick={() => setStarted(true)} className="mt-2 min-h-[44px] text-xs text-[var(--accent-info)] underline underline-offset-4">Show saved estimates</button>
          ) : null}
          {query || chosen || side ? (
            <button type="button" onClick={clear} className="mt-2 min-h-[44px] text-xs text-[var(--accent-info)] underline underline-offset-4">Clear filters</button>
          ) : null}
        </div>
      )}
      {rows.length > shown ? (
        <button type="button" data-testid="show-more" onClick={() => setShown((n) => n + PAGE)} className={more}>
          Show more ({rows.length - shown} left)
        </button>
      ) : null}

      <div className="mt-2"><ProjectionConditions ranges={ranges} /></div>
      <details className="card mt-3 px-4 py-1 text-xs text-[var(--text-secondary)]" data-testid="player-evidence">
        <summary className="min-h-[44px] cursor-pointer py-3">Evidence</summary>
        <div className="space-y-2 pb-3 leading-relaxed">
          <p>
            These estimates come from fixed models that were tested on past games. The test did not settle whether they are
            reliable enough to rely on, so they are published as experimental.
          </p>
          <p data-testid="validation-notice">Test record: {forecast.not_validated}</p>
        </div>
      </details>
      <Disclosure title="Forecast details" className="mt-1 px-4">
        <p data-projection-timing>{PROJECTION_TIMING}</p>
        <p>
          {ranges ? 'Hover a range to see its 50% and 90% versions. The percentages are the levels the ranges were built for, not a measured hit rate. ' : ''}
          Players confirmed unavailable by ESPN are hidden from today’s slate; uncertain statuses are not treated as confirmed absences. A dash means the publisher held that estimate back, for the reason shown on the card. Each game is issued once and
          is not revised.
        </p>
      </Disclosure>
    </section>
  )
}
