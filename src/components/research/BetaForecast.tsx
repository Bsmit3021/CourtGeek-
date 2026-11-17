'use client'

import { useMemo, useState } from 'react'

import {
  DISCLAIMER, PREGAME, STATS,
  type BetaForecast as Forecast, type BetaGame, type BetaPlayer, type Cell, type Stat,
} from '@/lib/betaForecastSchema'

/*
 * Forecast Lab. Renders the published `beta-forecast-1` artifact and computes nothing: every number
 * is a frozen-model output written by the backend. A withheld statistic shows an em dash and its
 * reason, and never suppresses the statistics beside it. Participation is a model probability that
 * the player appears, not a confidence level.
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

function StatusCell({ g, p }: { g: BetaGame; p: BetaPlayer }) {
  const withheld = allWithheld(p)
  const pregame = g.timing.mode === PREGAME
  const label = withheld ? 'Withheld' : pregame ? 'Pregame' : 'Late-issued'
  const color = withheld ? 'var(--text-tertiary)' : pregame ? 'var(--text-primary)' : 'var(--warning, #d97706)'
  return (
    <td className="px-3 py-2">
      <span
        className="whitespace-nowrap rounded-full border border-[var(--border-color)] px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide"
        style={{ color }}
        title={withheld ? p.stats.pts.reason ?? undefined : g.timing.note ?? undefined}
        data-testid={`status-${p.athlete_id}`}
      >
        {label}
      </span>
      <div className="numeric mt-1 whitespace-nowrap text-[10px] text-[var(--text-tertiary)]">{etStamp(g.timing.issued_at_utc)}</div>
    </td>
  )
}

export function BetaForecastSection({ forecast }: { forecast: Forecast }) {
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

      <div className="mt-4 flex flex-wrap gap-2" role="group" aria-label="Forecast type" data-testid="kind">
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
            {STATS.map((s) => <option key={s} value={s}>Sort by {LABEL[s]}</option>)}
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

      <details className="card mt-4 p-4 text-xs leading-relaxed text-[var(--text-secondary)]" data-testid="methodology">
        <summary className="cursor-pointer text-sm font-semibold text-[var(--text-primary)]">Methodology and data provenance</summary>
        <ul className="mt-3 list-disc space-y-1.5 pl-5">
          <li>Estimates come from CourtGeek&apos;s frozen LightGBM models: participation, minutes, and PTS/REB/AST. Nothing is retrained or computed in the browser.</li>
          <li>Features close at tip-off minus a 4-hour post-game lag; no statistic from the game being forecast is read.</li>
          <li><strong>P(plays)</strong> is the participation model&apos;s probability that the player appears. It is not a confidence level, and no calibrated prediction intervals are shown.</li>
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
