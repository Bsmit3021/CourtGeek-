'use client'

import { Fragment, useMemo, useState } from 'react'

import {
  DISCLAIMER, INTERVAL_LABEL, INTERVAL_LEVELS, PREGAME, STATS,
  type BetaForecast as Forecast, type BetaGame, type BetaPlayer, type Cell, type Stat,
} from '@/lib/betaForecastSchema'

/*
 * Forecast Lab. Renders the published `beta-forecast-2` artifact (and `beta-forecast-1`, which is
 * the same artifact without intervals) and computes nothing: every number is a frozen-model output
 * written by the backend, bounds included. A withheld statistic shows an em dash and its reason,
 * and never suppresses the statistics beside it. Participation is a model probability that the
 * player appears, not a confidence level, and the intervals are nominal coverage, not accuracy.
 */

const LABEL: Record<Stat, string> = { pts: 'PTS', reb: 'REB', ast: 'AST' }
const num = (x: number | null | undefined, d = 1) => (x === null || x === undefined ? '—' : x.toFixed(d))
const pct = (x: number | null) => (x === null ? '—' : `${Math.round(x * 100)}%`)
const ET = 'America/New_York'
const etDate = (iso: string) => new Date(iso).toLocaleDateString('en-CA', { timeZone: ET })
const etTime = (iso: string) =>
  new Date(iso).toLocaleTimeString('en-US', { timeZone: ET, hour: 'numeric', minute: '2-digit' }) + ' ET'
const etStamp = (iso: string) =>
  new Date(iso).toLocaleString('en-US', { timeZone: ET, month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) + ' ET'

type SortKey = 'name' | 'pts' | 'reb' | 'ast' | 'min' | 'part'

/** One observed game from the published player-history artifact (`player_history.json`). */
export interface ObservedGame { date_utc: string; minutes: number | null; pts: number | null; reb: number | null; ast: number | null }
export type ObservedHistory = Record<string, ObservedGame[]>

/**
 * Average of the player's last five observed games that finished before this game's tip-off, so a
 * late-issued estimate is never compared against the game it describes. Null when none exist.
 */
export function recentAverage(games: ObservedGame[] | undefined, stat: Stat, tipoffUtc: string): { avg: number; n: number } | null {
  const tip = Date.parse(tipoffUtc)
  const vals = (games ?? [])
    .filter((o) => Date.parse(o.date_utc) < tip && o[stat] !== null)
    .slice(-5)
    .map((o) => o[stat] as number)
  return vals.length ? { avg: vals.reduce((a, b) => a + b, 0) / vals.length, n: vals.length } : null
}
interface Row { p: BetaPlayer; g: BetaGame }

const sortValue = (r: Row, k: SortKey): number | string | null => {
  if (k === 'name') return r.p.name
  if (k === 'min') return r.p.minutes.value
  if (k === 'part') return r.p.participation
  return r.p.stats[k].value
}

const allWithheld = (p: BetaPlayer) => STATS.every((s) => p.stats[s].value === null)

const control =
  'min-h-[40px] w-full rounded-full border border-[var(--border-color)] bg-[var(--input-bg)] px-4 text-xs text-[var(--text-primary)]'

function SummaryCard({ label, value, detail, testid }: { label: string; value: string; detail: string; testid: string }) {
  return (
    <div className="card p-4" data-testid={testid}>
      <p className="eyebrow">{label}</p>
      <p className="numeric mt-2 text-lg font-semibold sm:text-xl text-[var(--text-primary)]">{value}</p>
      <p className="mt-1 text-xs leading-snug text-[var(--text-tertiary)]">{detail}</p>
    </div>
  )
}

function StatCell({ cell, testid }: { cell: Cell; testid: string }) {
  if (cell.value === null) {
    return (
      <td className="numeric px-3 py-2 text-right text-[var(--text-tertiary)]" title={cell.reason ?? undefined} data-testid={testid}>
        —
      </td>
    )
  }
  return <td className="numeric px-3 py-2 text-right font-semibold" data-testid={testid}>{num(cell.value)}</td>
}

function status(g: BetaGame, p: BetaPlayer) {
  const withheld = allWithheld(p)
  const pregame = g.timing.mode === PREGAME
  return {
    label: withheld ? 'Withheld' : pregame ? 'Pregame' : 'Late-issued',
    color: withheld ? 'var(--text-tertiary)' : pregame ? 'var(--text-primary)' : 'var(--warning, #d97706)',
    title: withheld ? p.stats.pts.reason ?? undefined : g.timing.note ?? undefined,
  }
}

function StatusPill({ g, p }: { g: BetaGame; p: BetaPlayer }) {
  const st = status(g, p)
  return (
    <span
      className="whitespace-nowrap rounded-full border border-[var(--border-color)] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide"
      style={{ color: st.color }}
      title={st.title}
      data-testid={`card-status-${p.athlete_id}`}
    >
      {st.label}
    </span>
  )
}

const MIN_LABEL = 'MIN'

/**
 * One row of nominal ranges, or nothing at all.
 *
 * Every number comes from the artifact. A cell whose bounds were withheld says so instead of
 * showing a range, and a v1 cell, which carries no interval block, renders nothing rather than a
 * row of dashes that would read as missing data.
 */
function IntervalRow({ label, cell, id }: { label: string; cell: Cell; id: string }) {
  const iv = cell.intervals
  if (iv === undefined) return null
  if (iv.status !== 'predicted') {
    return (
      <Fragment>
        <dt className="text-[var(--text-tertiary)]">{label} range</dt>
        <dd className="text-right text-[var(--text-tertiary)]" title={iv.reason} data-testid={`card-range-${id}`}>—</dd>
      </Fragment>
    )
  }
  return (
    <Fragment>
      <dt className="text-[var(--text-tertiary)]">{label} range</dt>
      <dd className="numeric text-right" data-testid={`card-range-${id}`}>
        {INTERVAL_LEVELS.map((lvl) => (
          <span key={lvl} className="ml-2 inline-block whitespace-nowrap first:ml-0">
            <span className="text-[var(--text-tertiary)]">{INTERVAL_LABEL[lvl]} </span>
            {num(iv.levels[lvl].lower)}–{num(iv.levels[lvl].upper)}
          </span>
        ))}
      </dd>
    </Fragment>
  )
}

/** True when any cell on this player carries bounds, so the footnote is only shown where it applies. */
function hasIntervals(p: BetaPlayer): boolean {
  return [p.minutes, ...STATS.map((s) => p.stats[s])].some((c) => c.intervals?.status === 'predicted')
}

function ForecastCard({ g, p, primary, history }: { g: BetaGame; p: BetaPlayer; primary: Stat; history?: ObservedGame[] }) {
  const main = p.stats[primary]
  const trend = main.value === null ? null : recentAverage(history, primary, g.tipoff_utc)
  const others = STATS.filter((s) => s !== primary)
  const reasons = Array.from(new Set([...STATS.map((s) => p.stats[s].reason), p.minutes.reason, ...p.reasons].filter(Boolean)))
  return (
    <article className="card flex flex-col p-4" data-testid={`card-${p.athlete_id}`}>
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="truncate text-sm font-semibold text-[var(--text-primary)]">{p.name}</h3>
          <p className="mt-0.5 text-xs text-[var(--text-tertiary)]">
            {p.team} vs {p.opponent} · <span className="numeric">{etTime(g.tipoff_utc)}</span>
          </p>
        </div>
        <StatusPill g={g} p={p} />
      </div>

      <div className="mt-3 flex items-end gap-2">
        <span className="numeric text-4xl font-semibold leading-none text-[var(--text-primary)]" data-testid={`card-${primary}-${p.athlete_id}`}>
          {num(main.value)}
        </span>
        <span className="pb-1 text-xs font-semibold text-[var(--text-secondary)]">proj. {LABEL[primary]}</span>
      </div>
      <p className="mt-1.5 text-xs text-[var(--text-tertiary)]" data-testid={`card-trend-${p.athlete_id}`}>
        {main.value === null
          ? `Withheld: ${main.reason}`
          : trend
            ? <>Last {trend.n} games avg <span className="numeric text-[var(--text-secondary)]">{num(trend.avg)}</span> {LABEL[primary]} (observed)</>
            : 'No recent observed games'}
      </p>

      <dl className="mt-3 grid grid-cols-2 gap-2 border-t border-[var(--border-color)] pt-3 text-xs">
        {others.map((s) => (
          <div key={s} title={p.stats[s].reason ?? undefined}>
            <dt className="text-[var(--text-tertiary)]">{LABEL[s]}</dt>
            <dd className="numeric font-semibold text-[var(--text-primary)]" data-testid={`card-${s}-${p.athlete_id}`}>{num(p.stats[s].value)}</dd>
          </div>
        ))}
      </dl>

      <details className="mt-3 text-xs text-[var(--text-secondary)]">
        <summary className="cursor-pointer text-[var(--text-tertiary)] hover:text-[var(--text-primary)]">Breakdown</summary>
        <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1.5">
          <dt className="text-[var(--text-tertiary)]">Expected minutes</dt>
          <dd className="numeric text-right" data-testid={`card-min-${p.athlete_id}`}>{num(p.minutes.value)}</dd>
          <dt className="text-[var(--text-tertiary)]">P(plays)</dt>
          <dd className="numeric text-right" data-testid={`card-part-${p.athlete_id}`}>{pct(p.participation)}</dd>
          {(['minutes', ...STATS] as const).filter((k) => p.baseline_8b[k] !== undefined).map((k) => (
            <Fragment key={k}>
              <dt className="text-[var(--text-tertiary)]">Baseline model {k === 'minutes' ? 'MIN' : LABEL[k]}</dt>
              <dd className="numeric text-right">{num(p.baseline_8b[k])}</dd>
            </Fragment>
          ))}
          <dt className="text-[var(--text-tertiary)]">Issued</dt>
          <dd className="numeric text-right">{etStamp(g.timing.issued_at_utc)}</dd>
          <IntervalRow label={MIN_LABEL} cell={p.minutes} id={`min-${p.athlete_id}`} />
          {STATS.map((s) => (
            <IntervalRow key={s} label={LABEL[s]} cell={p.stats[s]} id={`${s}-${p.athlete_id}`} />
          ))}
        </dl>
        {reasons.length > 0 && <p className="mt-2 break-words text-[var(--text-tertiary)]">Withheld because: {reasons.join('; ')}</p>}
        <p className="mt-2 text-[10px] text-[var(--text-tertiary)]">
          P(plays) is the chance the player appears, not confidence in these numbers. Baseline model = the simpler 8B reference model.
        </p>
        {hasIntervals(p) && (
          <p className="mt-1.5 text-[10px] text-[var(--text-tertiary)]" data-testid={`card-range-note-${p.athlete_id}`}>
            Ranges are research estimates at nominal 50/80/90% coverage, not guaranteed accuracy: the frozen
            conformal offsets measured on a development fold, conditional on the player appearing. No coverage
            was measured for an upcoming game and Step 8D.1 remains INCONCLUSIVE.
          </p>
        )}
      </details>
    </article>
  )
}

function StatusCell({ g, p }: { g: BetaGame; p: BetaPlayer }) {
  const { label, color, title } = status(g, p)
  return (
    <td className="px-3 py-2">
      <span
        className="whitespace-nowrap rounded-full border border-[var(--border-color)] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide"
        style={{ color }}
        title={title}
        data-testid={`status-${p.athlete_id}`}
      >
        {label}
      </span>
      <div className="numeric mt-1 whitespace-nowrap text-[10px] text-[var(--text-tertiary)]">{etStamp(g.timing.issued_at_utc)}</div>
    </td>
  )
}

const PAGE = 48

export function BetaForecastSection({ forecast, history = {} }: { forecast: Forecast; history?: ObservedHistory }) {
  const [view, setView] = useState<'cards' | 'table'>('cards')
  const [limit, setLimit] = useState(PAGE)
  const c = forecast.counts
  const dates = useMemo(() => Array.from(new Set(forecast.games.map((g) => etDate(g.tipoff_utc)))).sort(), [forecast])
  const teams = useMemo(() => Array.from(new Set(forecast.games.flatMap((g) => [g.away, g.home]))).sort(), [forecast])
  const pregameCount = forecast.games.filter((g) => g.timing.mode === PREGAME).length
  const lateCount = forecast.games.length - pregameCount
  const [kind, setKind] = useState<'pregame' | 'late'>(pregameCount > 0 || lateCount === 0 ? 'pregame' : 'late')
  const [date, setDate] = useState('all')
  const [team, setTeam] = useState('all')
  const [game, setGame] = useState('all')
  const [query, setQuery] = useState('')
  const [showWithheld, setShowWithheld] = useState(false)
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: 'pts', desc: true })

  const games = useMemo(
    () => forecast.games.filter(
      (g) => (g.timing.mode === PREGAME) === (kind === 'pregame') && (date === 'all' || etDate(g.tipoff_utc) === date) && (team === 'all' || g.home === team || g.away === team),
    ),
    [forecast, kind, date, team],
  )
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    const out: Row[] = []
    for (const g of games) {
      if (game !== 'all' && g.game_id !== game) continue
      for (const p of g.players) {
        if (team !== 'all' && p.team !== team) continue
        if (q && !p.name.toLowerCase().includes(q)) continue
        if (!showWithheld && allWithheld(p)) continue
        out.push({ p, g })
      }
    }
    const dir = sort.desc ? -1 : 1
    return out.sort((a, b) => {
      const x = sortValue(a, sort.key)
      const y = sortValue(b, sort.key)
      if (x === null && y === null) return a.p.name.localeCompare(b.p.name)
      if (x === null) return 1 // absent values always sink, whatever the direction
      if (y === null) return -1
      if (typeof x === 'string') return dir * x.localeCompare(String(y))
      return dir * ((x as number) - (y as number)) || a.p.name.localeCompare(b.p.name)
    })
  }, [games, game, team, query, showWithheld, sort])
  const primary: Stat = (STATS as readonly string[]).includes(sort.key) ? (sort.key as Stat) : 'pts'

  const hiddenWithheld = forecast.games.reduce((n, g) => n + g.players.filter(allWithheld).length, 0)
  const q = forecast.quarantine as { quarantined_team_games?: unknown[] }
  const quarantined = Array.isArray(q.quarantined_team_games) ? q.quarantined_team_games.length : 0

  const header = (key: SortKey, label: string, right = true) => (
    <th
      key={key}
      scope="col"
      className={`px-3 py-2 ${right ? 'text-right' : 'text-left'}`}
      aria-sort={sort.key === key ? (sort.desc ? 'descending' : 'ascending') : 'none'}
    >
      <button
        type="button"
        className="font-semibold hover:text-[var(--text-primary)]"
        onClick={() => setSort((s) => ({ key, desc: s.key === key ? !s.desc : key !== 'name' }))}
        data-testid={`sort-${key}`}
      >
        {label}{sort.key === key ? (sort.desc ? ' ↓' : ' ↑') : ''}
      </button>
    </th>
  )

  return (
    <div>
      <header className="mb-4">
        <p className="eyebrow">Player research</p>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <h1 className="text-2xl">Forecast Lab</h1>
          <span
            className="rounded-full border border-[var(--border-color)] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide"
            style={{ color: 'var(--warning, #d97706)' }}
          >
            Beta
          </span>
        </div>
      </header>

      <div role="note" className="card mb-4 px-4 py-3 text-xs leading-relaxed text-[var(--text-secondary)]" data-testid="beta-banner">
        <span className="font-semibold text-[var(--text-primary)]">{DISCLAIMER}.</span> {forecast.not_validated}
      </div>

      <section className="grid grid-cols-2 gap-3 lg:grid-cols-4" data-testid="beta-counts">
        <SummaryCard
          testid="card-eligible"
          label="Eligible forecasts"
          value={`${c.stat_estimates_displayed} / ${c.stat_estimates_generated}`}
          detail={`PTS/REB/AST estimates · ${c.players} players in ${c.games} games · ${c.stat_estimates_withheld} withheld`}
        />
        <SummaryCard
          testid="card-integrity"
          label="Data integrity"
          value={forecast.gate.permitted ? 'Passed' : 'Refused'}
          detail={`Player-integrity gate · ${quarantined} quarantined team-games · warehouse ${forecast.warehouse_sha256.slice(0, 8)}`}
        />
        <SummaryCard
          testid="card-limitations"
          label="Known limitations"
          value="Not validated"
          detail="8D.1 inconclusive · no calibrated intervals · no sportsbook comparison"
        />
        <SummaryCard
          testid="card-freshness"
          label="Forecast freshness"
          value={etStamp(forecast.generated_at_utc)}
          detail={`${c.pregame_games} pregame · ${c.late_issued_games} late-issued after tip-off`}
        />
      </section>

      <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
      <div className="flex flex-wrap gap-2" role="group" aria-label="Forecast type" data-testid="kind">
        {([['pregame', `Pregame forecasts (${pregameCount} games)`], ['late', `Late-issued estimates (${lateCount} games)`]] as const).map(([k, label]) => (
          <button
            key={k}
            type="button"
            aria-pressed={kind === k}
            onClick={() => { setKind(k); setGame('all') }}
            className={`min-h-[40px] rounded-full border border-[var(--border-color)] px-4 text-xs font-semibold transition-colors hover:border-[var(--border-hover)] ${kind === k ? 'is-selected' : ''}`}
            data-testid={`kind-${k}`}
          >
            {label}
          </button>
        ))}
      </div>
      <div className="flex gap-1 rounded-full border border-[var(--border-color)] p-1" role="group" aria-label="View" data-testid="view">
        {(['cards', 'table'] as const).map((v) => (
          <button
            key={v}
            type="button"
            aria-pressed={view === v}
            onClick={() => setView(v)}
            className={`min-h-[32px] rounded-full px-4 text-xs font-semibold capitalize ${view === v ? 'is-selected' : 'text-[var(--text-secondary)]'}`}
            data-testid={`view-${v}`}
          >
            {v}
          </button>
        ))}
      </div>
      </div>
      {kind === 'late' && (
        <p role="note" className="mt-2 text-xs text-[var(--text-secondary)]" data-testid="late-note" style={{ color: 'var(--warning, #d97706)' }}>
          Issued after tip-off from pre-cutoff data only. These are historical estimates, not pregame forecasts.
        </p>
      )}
      {kind === 'pregame' && pregameCount === 0 && (
        <p className="mt-2 text-xs text-[var(--text-secondary)]" data-testid="no-pregame">
          No pregame forecast has been issued yet. Games are issued up to 150 minutes before tip-off.
        </p>
      )}

      <section className="card mt-4 p-3 sm:p-4" aria-label="Filters">
        <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
          <select aria-label="Date" className={control} value={date} onChange={(e) => { setDate(e.target.value); setGame('all') }}>
            <option value="all">All dates</option>
            {dates.map((d) => <option key={d} value={d}>{d}</option>)}
          </select>
          <select aria-label="Team" className={control} value={team} onChange={(e) => { setTeam(e.target.value); setGame('all') }}>
            <option value="all">All teams</option>
            {teams.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
          <select aria-label="Game" className={control} value={game} onChange={(e) => setGame(e.target.value)}>
            <option value="all">All games</option>
            {games.map((g) => <option key={g.game_id} value={g.game_id}>{g.fixture}</option>)}
          </select>
          <input aria-label="Player" type="search" placeholder="Player" className={control} value={query} onChange={(e) => setQuery(e.target.value)} />
          <select
            aria-label="Statistic"
            className={`${control} col-span-2 md:col-span-1`}
            value={sort.key}
            onChange={(e) => setSort({ key: e.target.value as SortKey, desc: e.target.value !== 'name' })}
          >
            {STATS.map((s) => <option key={s} value={s}>{LABEL[s]} (sort and feature)</option>)}
            <option value="min">Sort by minutes</option>
            <option value="part">Sort by participation</option>
            <option value="name">Sort by name</option>
          </select>
        </div>

        <div className="mt-3 flex gap-2 overflow-x-auto pb-1" role="group" aria-label="Matchups" data-testid="matchups">
          <button
            type="button"
            aria-pressed={game === 'all'}
            onClick={() => setGame('all')}
            className={`shrink-0 rounded-full border border-[var(--border-color)] px-4 py-2 text-xs font-semibold transition-colors hover:border-[var(--border-hover)] ${game === 'all' ? 'is-selected' : ''}`}
          >
            All games
          </button>
          {games.map((g) => (
            <button
              key={g.game_id}
              type="button"
              aria-pressed={game === g.game_id}
              onClick={() => setGame(g.game_id)}
              className={`shrink-0 rounded-full border border-[var(--border-color)] px-4 py-1.5 text-left text-xs transition-colors hover:border-[var(--border-hover)] ${game === g.game_id ? 'is-selected' : ''}`}
              data-testid={`matchup-${g.game_id}`}
            >
              <span className="block font-semibold">{g.fixture}</span>
              <span className="numeric block text-[10px] opacity-80">{etTime(g.tipoff_utc)}</span>
            </button>
          ))}
        </div>

        <label className="mt-3 inline-flex items-center gap-2 text-xs text-[var(--text-secondary)]">
          <input type="checkbox" checked={showWithheld} onChange={(e) => setShowWithheld(e.target.checked)} />
          Include the {hiddenWithheld} players whose PTS/REB/AST are all withheld
        </label>
      </section>

      {view === 'cards' ? (
        rows.length === 0 ? (
          <p className="card mt-4 p-6 text-sm text-[var(--text-secondary)]" data-testid="empty">No estimates match these filters.</p>
        ) : (
          <section className="mt-4" aria-label="Player forecast cards">
            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" data-testid="cards">
              {rows.slice(0, limit).map(({ p, g }) => (
                <ForecastCard key={`${g.game_id}-${p.athlete_id}`} g={g} p={p} primary={primary} history={history[p.athlete_id]} />
              ))}
            </div>
            {rows.length > limit && (
              <button
                type="button"
                onClick={() => setLimit((n) => n + PAGE)}
                className="mx-auto mt-4 block min-h-[40px] rounded-full border border-[var(--border-color)] px-5 text-xs font-semibold hover:border-[var(--border-hover)]"
                data-testid="show-more"
              >
                Show more ({rows.length - limit} remaining)
              </button>
            )}
          </section>
        )
      ) : (
      <section className="card mt-4 p-0" aria-label="Player projections">
        {rows.length === 0 ? (
          <p className="p-6 text-sm text-[var(--text-secondary)]" data-testid="empty">No estimates match these filters.</p>
        ) : (
          <div className="overflow-x-auto" role="region" aria-label="Player projections table" tabIndex={0}>
            <table className="w-full min-w-[760px] text-sm">
              <thead className="text-xs text-[var(--text-tertiary)]">
                <tr className="border-b border-[var(--border-color)]">
                  {header('name', 'Player', false)}
                  {STATS.map((s) => header(s, LABEL[s]))}
                  {header('min', 'Exp. MIN')}
                  {header('part', 'P(plays)')}
                  <th scope="col" className="px-3 py-2 text-left font-semibold">Status</th>
                </tr>
              </thead>
              <tbody>
                {rows.map(({ p, g }) => (
                  <tr
                    key={`${g.game_id}-${p.athlete_id}`}
                    className="border-t border-[var(--border-color)] hover:bg-[var(--card-hover)]"
                    data-testid={`player-${p.athlete_id}`}
                  >
                    <td className="px-3 py-2">
                      <div className="font-semibold text-[var(--text-primary)]">{p.name}</div>
                      <div className="text-xs text-[var(--text-tertiary)]">{p.team} vs {p.opponent}</div>
                    </td>
                    {STATS.map((s) => <StatCell key={s} cell={p.stats[s]} testid={`${s}-${p.athlete_id}`} />)}
                    <StatCell cell={p.minutes} testid={`min-${p.athlete_id}`} />
                    <td className="numeric px-3 py-2 text-right" title={p.participation === null ? p.reasons.join('; ') : undefined}>
                      {pct(p.participation)}
                    </td>
                    <StatusCell g={g} p={p} />
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      )}

      <details className="card mt-4 p-4 text-xs leading-relaxed text-[var(--text-secondary)]" data-testid="methodology">
        <summary className="cursor-pointer text-sm font-semibold text-[var(--text-primary)]">Methodology and data provenance</summary>
        <ul className="mt-3 list-disc space-y-1.5 pl-5">
          <li>Estimates come from CourtGeek&apos;s frozen LightGBM models: participation, minutes, and PTS/REB/AST. Nothing is retrained or computed in the browser.</li>
          <li>Features close at tip-off minus a 4-hour post-game lag; no statistic from the game being forecast is read.</li>
          <li><strong>P(plays)</strong> is the participation model&apos;s probability that the player appears. It is not a confidence level.</li>
          <li><strong>Ranges</strong> in a player&apos;s breakdown are the frozen 8D.2 split-conformal intervals at nominal 50/80/90% coverage, conditional on the player appearing and not multiplied by P(plays). The offsets were fitted on a development fold; no coverage was measured for an upcoming game, so nominal is not a measured or guaranteed figure. A stat with no range says why.</li>
          <li><strong>Pregame</strong> rows were issued before tip-off. <strong>Late-issued</strong> rows were produced after tip-off from pre-cutoff data only and are not pregame forecasts.</li>
          <li>A dash means the estimate was withheld; hover it for the reason. PTS, REB and AST are withheld together when the opponent&apos;s history is quarantined or stale; participation and minutes don&apos;t read that history.</li>
          <li>No sportsbook lines are shown: no verified, timestamped player lines are available for a valid comparison.</li>
        </ul>
        <p className="numeric mt-3 break-all text-[10px] text-[var(--text-tertiary)]">
          models {String(forecast.model_provenance.inference_version)} · warehouse {forecast.warehouse_sha256.slice(0, 16)} ·
          forecast {forecast.forecast_sha256.slice(0, 16)} · generated {forecast.generated_at_utc}
        </p>
      </details>
    </div>
  )
}
