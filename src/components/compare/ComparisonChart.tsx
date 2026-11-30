'use client'

import { useState } from 'react'
import { SIDE_COLOR, SideMark } from '@/components/compare/SideMark'
import type { Side } from '@/lib/compareParams'
// Types only: the comparison module reaches the server-side readers.
import type { ComparedGame } from '@/lib/playerComparison'
import { cn } from '@/lib/utils'

const STATS = [
  { key: 'pts', label: 'PTS', name: 'Points' },
  { key: 'reb', label: 'REB', name: 'Rebounds' },
  { key: 'ast', label: 'AST', name: 'Assists' },
  { key: 'min', label: 'MIN', name: 'Minutes' },
] as const
const HEIGHT = 180
const PAD = 8

export interface ChartSeries { name: string; games: ComparedGame[] }

const day = (value: string) =>
  new Date(value).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'America/New_York' })
const matchup = (game: ComparedGame) => `${day(game.dateUtc)}${game.opponent ? ` ${game.home === false ? '@' : 'vs'} ${game.opponent}` : ''}`
const ago = (n: number) => (n === 0 ? 'Latest appearance' : `${n} ${n === 1 ? 'appearance' : 'appearances'} earlier`)

/**
 * Both players' recent games on one scale, aligned by appearance with the
 * latest at the right. Position `n` is each player's own n-th most recent game,
 * not a shared date; the readout names both dates. A missing value leaves a gap.
 */
export function ComparisonChart({ a, b }: { a: ChartSeries; b: ChartSeries }) {
  const [stat, setStat] = useState<(typeof STATS)[number]['key']>('pts')
  const [back, setBack] = useState(0)
  const slots = Math.max(a.games.length, b.games.length)
  const chosen = STATS.find((s) => s.key === stat)!
  const sides: Array<[Side, ChartSeries]> = [['a', a], ['b', b]]
  const peak = Math.max(0, ...sides.flatMap(([, s]) => s.games.map((g) => g[stat] ?? 0)))
  const step = peak > 20 ? 10 : 5
  const top = Math.max(step, Math.ceil(peak / step) * step)
  const ticks = [top, top / 2, 0]
  /** Percent across the plot for the game `n` appearances before the latest. */
  const x = (n: number) => (slots <= 1 ? 50 : 97 - (n / (slots - 1)) * 94)
  const y = (value: number) => PAD + (1 - value / top) * (HEIGHT - 2 * PAD)
  const at = (series: ChartSeries, n: number) => series.games[series.games.length - 1 - n]
  const current = Math.min(back, Math.max(slots - 1, 0))
  const describe = (series: ChartSeries, n: number) => {
    const game = at(series, n)
    if (!game) return `${series.name}: no appearance this far back`
    return `${series.name}: ${game[stat] ?? 'not published'} (${matchup(game)})`
  }

  return (
    <div className="card p-3" data-comparison-chart={stat}>
      <div role="group" aria-label="Chart statistic" className="flex flex-wrap gap-1">
        {STATS.map((s) => (
          <button key={s.key} type="button" aria-pressed={stat === s.key} aria-label={`Chart ${s.name.toLowerCase()}`} onClick={() => setStat(s.key)}
            className={cn('min-h-[44px] min-w-[52px] rounded-md border px-3 font-numeric text-xs',
              stat === s.key ? 'is-selected' : 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]')}>{s.label}</button>
        ))}
      </div>

      {slots === 0 ? (
        <p role="status" className="mt-3 text-sm text-[var(--text-secondary)]">Neither player has a recorded appearance to chart.</p>
      ) : (
        <>
          <ul aria-label="Chart key" className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-[var(--text-primary)]">
            {sides.map(([side, series]) => (
              <li key={side} className="flex items-center gap-1.5"><SideMark side={side} />{series.name}
                <span className="font-numeric text-[var(--text-tertiary)]">{series.games.length} GP</span></li>
            ))}
          </ul>
          <div className="mt-2 flex gap-1">
            <div aria-hidden="true" className="relative w-6 shrink-0 font-numeric text-[10px] text-[var(--text-tertiary)]" style={{ height: HEIGHT }}>
              {ticks.map((tick) => <span key={tick} className="absolute right-0 -translate-y-1/2" style={{ top: y(tick) }}>{tick}</span>)}
            </div>
            <svg width="100%" height={HEIGHT} role="img" className="min-w-0 flex-1 touch-pan-y"
              aria-label={`${chosen.name} by game for ${a.name} and ${b.name}, up to ${slots} recent appearances each. Values are in the table below.`}
              onPointerMove={(event) => {
                const box = event.currentTarget.getBoundingClientRect()
                if (!box.width || slots < 2) return
                const percent = ((event.clientX - box.left) / box.width) * 100
                setBack(Math.min(slots - 1, Math.max(0, Math.round(((97 - percent) / 94) * (slots - 1)))))
              }}>
              {ticks.map((tick) => <line key={tick} x1="0" x2="100%" y1={y(tick)} y2={y(tick)} stroke={tick === 0 ? 'var(--viz-axis)' : 'var(--viz-grid)'} />)}
              <line data-crosshair x1={`${x(current)}%`} x2={`${x(current)}%`} y1={0} y2={HEIGHT} stroke="var(--viz-axis)" strokeDasharray="3 3" />
              {sides.map(([side, series]) => (
                <g key={side} data-series={side}>
                  {Array.from({ length: slots }, (_, n) => {
                    const value = at(series, n)?.[stat]
                    if (value === null || value === undefined) return null
                    const earlier = at(series, n + 1)?.[stat]
                    return (
                      <g key={n}>
                        {earlier === null || earlier === undefined ? null : (
                          <line x1={`${x(n + 1)}%`} y1={y(earlier)} x2={`${x(n)}%`} y2={y(value)} stroke={SIDE_COLOR[side]} strokeWidth={2} />
                        )}
                      </g>
                    )
                  })}
                  {Array.from({ length: slots }, (_, n) => {
                    const value = at(series, n)?.[stat]
                    if (value === null || value === undefined) return null
                    const size = n === current ? 11 : 8
                    return (
                      <svg key={n} x={`${x(n)}%`} y={y(value)} overflow="visible" data-point={value}>
                        {side === 'a'
                          ? <circle r={size / 2} fill={SIDE_COLOR.a} stroke="var(--card-bg)" strokeWidth={1.5} />
                          : <rect x={-size / 2} y={-size / 2} width={size} height={size} fill={SIDE_COLOR.b} stroke="var(--card-bg)" strokeWidth={1.5} />}
                      </svg>
                    )
                  })}
                </g>
              ))}
            </svg>
          </div>
          <div aria-hidden="true" className="ml-7 flex justify-between font-numeric text-[10px] text-[var(--text-tertiary)]">
            <span>Earlier</span><span>Latest</span>
          </div>

          {slots > 1 ? (
            <label className="mt-1 block">
              <span className="sr-only">Inspect an appearance</span>
              <input type="range" min={0} max={slots - 1} step={1} value={slots - 1 - current}
                aria-valuetext={`${ago(current)}. ${describe(a, current)}. ${describe(b, current)}`}
                onChange={(event) => setBack(slots - 1 - Number(event.target.value))}
                className="min-h-[44px] w-full accent-[var(--accent-brand)]" />
            </label>
          ) : null}
          <div data-chart-readout className="text-xs text-[var(--text-secondary)]">
            <p className="font-numeric text-[11px] text-[var(--text-tertiary)]">{ago(current)} · {chosen.name}</p>
            {sides.map(([side, series]) => (
              <p key={side} className="flex items-start gap-1.5"><span className="mt-[3px]"><SideMark side={side} /></span>{describe(series, current)}</p>
            ))}
          </div>

          <details className="mt-1 text-xs text-[var(--text-secondary)]">
            <summary className="min-h-[44px] cursor-pointer py-3">Show every game as a table</summary>
            <table data-chart-table>
              <caption className="sr-only">{chosen.name} by appearance, latest first</caption>
              <thead>
                <tr>
                  <th scope="col" className="px-1">Back</th>
                  {sides.map(([side, series]) => <th key={side} scope="col" className="px-1 text-right normal-case">{series.name}</th>)}
                </tr>
              </thead>
              <tbody>
                {Array.from({ length: slots }, (_, n) => (
                  <tr key={n}>
                    <th scope="row" className="numeric px-1 py-1">{n === 0 ? 'Latest' : n}</th>
                    {sides.map(([side, series]) => {
                      const game = at(series, n)
                      return (
                        <td key={side} className="numeric px-1 py-1 text-right">
                          {game ? <><span className="text-[var(--text-primary)]">{game[stat] ?? '—'}</span>
                            <span className="block text-[10px] text-[var(--text-tertiary)]">{matchup(game)}</span></> : '—'}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
          <p className="mt-1 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            Games line up by how recent they are for each player, not by date.
          </p>
        </>
      )}
    </div>
  )
}
