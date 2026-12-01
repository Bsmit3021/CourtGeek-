'use client'

import Link from 'next/link'
import { useEffect, useMemo, useState } from 'react'

import { SidewaysScroll } from '@/components/primitives/SidewaysScroll'
import { Disclosure } from '@/components/primitives/Disclosure'
import { check, control, more } from '@/components/predictions/controls'
import { etDay, etStamp } from '@/components/predictions/format'
import { note } from '@/components/players/Estimate'
import type { GameForecast, LiveRecord } from '@/lib/artifacts'
import { easternDay } from '@/lib/courtside'
import { num, pct, signed } from '@/lib/format'
import { PROJECTION_STALE_AFTER_MS } from '@/lib/playerProjection'
import { cn } from '@/lib/utils'

export type PredictedGame = Pick<GameForecast, 'game_id' | 'date_utc' | 'p_home' | 'p_away' | 'exp_margin' | 'exp_total' | 'exp_home_score' | 'exp_away_score' | 'margin_sd' | 'total_sd'>
  & { home: { abbreviation: string; name: string }; away: { abbreviation: string; name: string } }

export interface GamePublication {
  generatedAt: string
  trainedThrough: string | null
  /** The last Eastern day carried onto this page. */
  through: string | null
  games: PredictedGame[]
  record: Pick<LiveRecord, 'n' | 'model' | 'margin' | 'total' | 'paired_vs_market' | 'median_lead_hours'> | null
}

type SortKey = 'time' | 'favorite' | 'close' | 'total'
const SORTS: Array<{ key: SortKey; label: string }> = [
  { key: 'time', label: 'Tip-off' }, { key: 'favorite', label: 'Strongest favorite' },
  { key: 'close', label: 'Closest game' }, { key: 'total', label: 'Highest total' },
]
const PAGE = 30
const strength = (g: PredictedGame) => Math.max(g.p_home, g.p_away)

export function sortGames(games: PredictedGame[], key: SortKey): PredictedGame[] {
  const byTime = (a: PredictedGame, b: PredictedGame) => a.date_utc.localeCompare(b.date_utc) || a.game_id.localeCompare(b.game_id)
  return [...games].sort((a, b) => (key === 'favorite' ? strength(b) - strength(a)
    : key === 'close' ? strength(a) - strength(b)
      : key === 'total' ? b.exp_total - a.exp_total : 0) || byTime(a, b))
}

const verdictText: Record<string, string> = {
  market_better: 'On the games with a closing line, the market was more accurate than the model.',
  model_better: 'On the games with a closing line, the model scored better than the market.',
}

/** Search, filter and sort over the published pre-game predictions. */
export function GamePanel({ publication, now }: { publication: GamePublication; now: number | null }) {
  const { games, record, generatedAt } = publication
  const [query, setQuery] = useState('')
  const [team, setTeam] = useState('')
  const [day, setDay] = useState('')
  const [sort, setSort] = useState<SortKey>('time')
  const [started, setStarted] = useState(false)
  const [shown, setShown] = useState(PAGE)

  const begun = now === null ? 0 : games.filter((g) => Date.parse(g.date_utc) <= now).length
  const includeStarted = started || (begun > 0 && begun === games.length)
  const open = useMemo(
    () => games.filter((g) => now === null || includeStarted || Date.parse(g.date_utc) > now),
    [games, now, includeStarted],
  )
  const days = useMemo(() => Array.from(new Set(open.map((g) => easternDay(g.date_utc)))).sort(), [open])
  const teams = useMemo(() => [...new Map(games.flatMap((g) => [g.away, g.home]).map((t) => [t.abbreviation, t.name]))]
    .sort((a, b) => a[1].localeCompare(b[1])), [games])
  const chosenDay = days.includes(day) ? day : ''
  const rows = useMemo(() => {
    const q = query.trim().toLowerCase()
    return sortGames(open.filter((g) => (!chosenDay || easternDay(g.date_utc) === chosenDay)
      && (!team || g.home.abbreviation === team || g.away.abbreviation === team)
      && (!q || [g.home, g.away].some((t) => t.name.toLowerCase().includes(q) || t.abbreviation.toLowerCase() === q))), sort)
  }, [open, chosenDay, team, query, sort])
  useEffect(() => setShown(PAGE), [query, team, chosenDay, sort, includeStarted])
  const outdated = now !== null && now - Date.parse(generatedAt) > PROJECTION_STALE_AFTER_MS

  return (
    <section aria-labelledby="game-predictions-title">
      <h2 id="game-predictions-title" className="sr-only">Game predictions</h2>
      <p className="mb-2 font-numeric text-[11px] text-[var(--text-tertiary)]" data-games-updated>
        Published {etStamp(generatedAt)}
      </p>
      {publication.trainedThrough ? <Disclosure title="Forecast details">
        <p className="font-numeric" data-trained-through>Results used through {etStamp(publication.trainedThrough)}</p>
      </Disclosure> : null}
      {outdated ? (
        <p role="status" data-stale="publication" className="mb-2 text-xs text-[var(--accent-warn)]">
          This publication is more than 36 hours old and may be out of date.
        </p>
      ) : null}

      <div className="grid grid-cols-2 gap-2 md:grid-cols-[minmax(160px,1.4fr)_repeat(3,minmax(0,1fr))]">
        <label className="col-span-2 min-w-0 md:col-span-1"><span className="sr-only">Search teams</span>
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Search teams" className={control} />
        </label>
        <label className="min-w-0"><span className="sr-only">Date</span>
          <select value={chosenDay} onChange={(e) => setDay(e.target.value)} className={control}>
            <option value="">All dates</option>
            {days.map((d) => <option key={d} value={d}>{etDay(`${d}T17:00:00Z`)}</option>)}
          </select>
        </label>
        <label className="min-w-0"><span className="sr-only">Team</span>
          <select value={team} onChange={(e) => setTeam(e.target.value)} className={control}>
            <option value="">All teams</option>
            {teams.map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </select>
        </label>
        <label className="col-span-2 min-w-0 md:col-span-1"><span className="sr-only">Sort games by</span>
          <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)} className={control}>
            {SORTS.map((s) => <option key={s.key} value={s.key}>Sort: {s.label}</option>)}
          </select>
        </label>
      </div>
      <div className="mb-1 flex flex-wrap items-center gap-x-4">
        {begun ? (
          <label className={check}>
            <input type="checkbox" checked={includeStarted} onChange={(e) => setStarted(e.target.checked)} />
            Include started games ({begun})
          </label>
        ) : null}
        <span role="status" className="ml-auto flex min-h-[44px] items-center font-numeric text-[11px] text-[var(--text-tertiary)]">
          {rows.length} {rows.length === 1 ? 'game' : 'games'}
        </span>
      </div>

      {rows.length ? (
        <SidewaysScroll label="Game predictions table" className="card">
          <table data-game-table className="min-w-[17.75rem] table-fixed sm:min-w-[34rem]">
            <caption className="sr-only">Published pre-game predictions</caption>
            <thead>
              <tr>
                <th scope="col" className="px-2">Game</th>
                <th scope="col" className="w-[5.25rem] px-1 text-right sm:w-24 sm:px-2">Win chance</th>
                <th scope="col" className="w-[5.25rem] px-1 text-right sm:w-24 sm:px-2"><abbr title="Projected score" className="no-underline">Score</abbr></th>
                <th scope="col" className="hidden w-28 px-2 text-right sm:table-cell">Home margin</th>
                <th scope="col" className="hidden w-28 px-2 text-right sm:table-cell">Total</th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, shown).map((g) => {
                const begunRow = now !== null && Date.parse(g.date_utc) <= now
                const sides = [g.away, g.home]
                return (
                  <tr key={g.game_id} data-predicted-game={g.game_id}>
                    <th scope="row" className="px-2 py-1.5 text-left align-top font-normal normal-case tracking-normal">
                      <Link href={`/games/${g.game_id}`} prefetch={false} aria-label={`${g.away.abbreviation} @ ${g.home.abbreviation}: ${g.away.name} at ${g.home.name}, game details`}
                        className="inline-flex min-h-[32px] items-center text-[13px] font-medium text-[var(--text-primary)] underline decoration-[var(--border-hover)] underline-offset-4 hover:text-[var(--accent-brand)]">
                        {g.away.abbreviation} @ {g.home.abbreviation}
                      </Link>
                      <span className="block text-[10px] leading-snug text-[var(--text-tertiary)]">{etStamp(g.date_utc)}</span>
                      {begunRow ? <span className="block text-[10px] text-[var(--accent-warn)]">Game started · saved pre-game figures</span> : null}
                      <span className="block font-numeric text-[10px] leading-snug text-[var(--text-secondary)] sm:hidden">
                        Margin {g.home.abbreviation} {signed(g.exp_margin)} ±{num(g.margin_sd, 1)} · Total {num(g.exp_total, 1)} ±{num(g.total_sd, 1)}
                      </span>
                    </th>
                    <td className="numeric px-1 py-2 text-right align-top text-xs sm:px-2">
                      {sides.map((t, i) => <span key={t.abbreviation} className="block whitespace-nowrap">
                        <span className="text-[var(--text-tertiary)]">{t.abbreviation}</span>{' '}
                        <span className="text-[var(--text-primary)]">{pct(i ? g.p_home : g.p_away, 0)}</span>
                      </span>)}
                    </td>
                    <td className="numeric px-1 py-2 text-right align-top text-xs sm:px-2">
                      {sides.map((t, i) => <span key={t.abbreviation} className="block whitespace-nowrap">
                        <span className="text-[var(--text-tertiary)]">{t.abbreviation}</span>{' '}
                        <span className="text-[var(--text-primary)]">{Math.round(i ? g.exp_home_score : g.exp_away_score)}</span>
                      </span>)}
                    </td>
                    <td className="numeric hidden px-2 py-2 text-right align-top text-xs sm:table-cell">
                      <span className="text-[var(--text-primary)]">{signed(g.exp_margin)}</span>{note(`±${num(g.margin_sd, 1)} SD`)}
                    </td>
                    <td className="numeric hidden px-2 py-2 text-right align-top text-xs sm:table-cell">
                      <span className="text-[var(--text-primary)]">{num(g.exp_total, 1)}</span>{note(`±${num(g.total_sd, 1)} SD`)}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </SidewaysScroll>
      ) : (
        <div className="card p-4">
          <p data-games-empty className="text-sm text-[var(--text-secondary)]">
            {games.length ? 'No games match these filters.' : 'No upcoming game predictions are published.'}
          </p>
          {query || team || chosenDay ? (
            <button type="button" onClick={() => { setQuery(''); setTeam(''); setDay('') }}
              className="mt-2 min-h-[44px] text-xs text-[var(--accent-info)] underline underline-offset-4">Clear filters</button>
          ) : null}
        </div>
      )}
      {rows.length > shown ? (
        <button type="button" onClick={() => setShown((n) => n + PAGE)} className={more}>Show more ({rows.length - shown} left)</button>
      ) : null}

      <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        Pre-game predictions from published team results; injuries and confirmed lineups are not inputs. The projected score
        is an average outcome, not an exact-score call. Margin is home minus away, and ±SD is one standard deviation of the
        model&apos;s spread of outcomes.
        {publication.through ? <> Games through {etDay(`${publication.through}T17:00:00Z`)} are listed here; see <Link prefetch={false} href="/games" className="text-[var(--accent-info)] underline underline-offset-4">Games</Link> for later dates.</> : null}
      </p>

      <details className="card mt-3 px-4 py-1 text-xs text-[var(--text-secondary)]" data-testid="game-evidence">
        <summary className="min-h-[44px] cursor-pointer py-3">Evidence: how saved game predictions have done</summary>
        {record && record.n > 0 ? (
          <div className="space-y-2 pb-3 leading-relaxed">
            <p>{record.n} finished games have a prediction saved before tip-off. The earliest saved one for each game is scored.</p>
            <dl className="tiles [--gap:0.5rem]">
              {([['Picked the winner', pct(record.model.accuracy)], ['Brier score', num(record.model.brier, 4)],
                ['Typical margin miss', `${num(record.margin.mae, 1)} pts`], ['Typical total miss', `${num(record.total.mae, 1)} pts`]] as const).map(([label, value]) => (
                <div key={label}><dt className="text-[var(--text-tertiary)]">{label}</dt><dd className="numeric text-sm text-[var(--text-primary)]">{value}</dd></div>
              ))}
            </dl>
            <p>
              Brier score runs from 0 (perfect) upward; lower is better. A miss is the mean absolute error.
              {record.median_lead_hours !== null ? ` Half of these were saved more than ${Math.round(record.median_lead_hours / 24)} days before the game.` : ''}
            </p>
            {record.paired_vs_market && verdictText[record.paired_vs_market.verdict] ? (
              <p data-market-verdict={record.paired_vs_market.verdict}>{verdictText[record.paired_vs_market.verdict]} ({record.paired_vs_market.n} games)</p>
            ) : <p data-market-verdict="unsettled">The comparison with closing market lines is not settled.</p>}
          </div>
        ) : <p className="pb-3">No finished game with a saved prediction has been scored yet.</p>}
      </details>
    </section>
  )
}
