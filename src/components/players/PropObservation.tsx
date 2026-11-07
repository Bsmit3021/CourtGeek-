'use client'

import { useId, useMemo, useState } from 'react'

import {
  average,
  defaultLine,
  HIT_WINDOWS,
  hitRate,
  lastGames,
  PROPS,
  propResult,
  propValue,
  RESULT_FILL,
  type HitWindow,
  type PropGame,
  type PropKey,
} from '@/lib/propObservation'
import type { PlayerOdds, SportsbookLine } from '@/lib/courtgeekPlayerProps'

export interface PropObservationProps {
  /** Published current-season games played, oldest first. DNPs excluded. */
  games: PropGame[]
  dnpGames: number
  opponent: { abbreviation: string; name: string }
  /** Recorded meetings with `opponent`, oldest first; null when unpublished. */
  h2h: PropGame[] | null
  /** All recorded meetings, which may exceed the published `h2h` rows. */
  h2hMeetings?: number
  /** Published sportsbook lines for the player's next game. */
  odds?: PlayerOdds | null
}

const chip = 'inline-flex min-h-[44px] items-center justify-center rounded-full border px-4 text-xs transition-colors'
const on = 'is-selected'
const off = 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]'

const fmt = (value: number | null, digits = 1) => (value === null ? '—' : value.toFixed(digits))
const shortDate = (iso: string) =>
  new Date(iso).toLocaleDateString('en-US', { month: 'numeric', day: 'numeric', timeZone: 'UTC' })

/**
 * Observed prop results for one player against a reader-chosen threshold.
 *
 * Every number is counted from completed games this site has published; the
 * line is the reader's own until verified sportsbook lines exist. No odds,
 * grades or confidence figures appear here because none are sourced.
 */
export function PropObservation({ games, dnpGames, opponent, h2h, h2hMeetings, odds }: PropObservationProps) {
  const [prop, setProp] = useState<PropKey>('pts')
  const [windowKey, setWindowKey] = useState<HitWindow>('l10')
  const [lines, setLines] = useState<Partial<Record<PropKey, number>>>({})
  // Which sportsbook line, if any, the threshold came from, per prop.
  const [books, setBooks] = useState<Partial<Record<PropKey, SportsbookLine>>>({})
  const lineId = useId()

  const values = useMemo(() => games.map((g) => propValue(g, prop)), [games, prop])
  const line = lines[prop] ?? defaultLine(values)
  const meta = PROPS.find((p) => p.key === prop)!

  // One timeframe drives the chart, average, hit rate and counts together.
  const timeframe = HIT_WINDOWS.find((w) => w.key === windowKey)!
  const windowGames = lastGames(games, timeframe.size)
  const windowValues = windowGames.map((g) => propValue(g, prop))
  const rate = hitRate(windowValues, line)
  const mean = average(windowValues)
  const h2hAverage = h2h ? average(h2h.map((g) => propValue(g, prop))) : null

  return (
    <section id="prop-observation" aria-labelledby="prop-observation-title" className="mb-8 scroll-mt-20">
      <div className="mb-3">
        <h2 id="prop-observation-title" className="text-sm">Prop observations</h2>
        <p className="mt-1 text-xs leading-relaxed text-[var(--text-secondary)]">
          Completed games only. Set your own line, or pick a sportsbook line below to measure it against the same games.
        </p>
      </div>

      <div role="tablist" aria-label="Prop" className="mb-4 flex flex-wrap gap-2">
        {PROPS.map((p) => (
          <button key={p.key} type="button" role="tab" aria-selected={prop === p.key} onClick={() => setProp(p.key)}
            className={`${chip} font-numeric ${prop === p.key ? on : off}`}>{p.label}</button>
        ))}
      </div>

      {!games.length ? (
        <p role="status" className="card p-4 text-sm text-[var(--text-secondary)]">
          No completed games published for this player this season, so there is no history to measure.
        </p>
      ) : (
        <div className="card p-4">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <Fact label={`${timeframe.label} average`} value={fmt(mean)} note={`${rate.sample} game${rate.sample === 1 ? '' : 's'}`} />
            <div>
              <label htmlFor={lineId} className="eyebrow block">{books[prop] ? `${books[prop]!.bookmaker} line` : 'Your line'}</label>
              <input id={lineId} type="number" inputMode="decimal" step={0.5} min={0} value={line}
                onChange={(e) => {
                  const next = Number(e.target.value)
                  if (e.target.value !== '' && Number.isFinite(next) && next >= 0) {
                    setLines((l) => ({ ...l, [prop]: next }))
                    setBooks((b) => ({ ...b, [prop]: undefined }))
                  }
                }}
                className="mt-1 min-h-[44px] w-24 rounded-md border border-[var(--border-color)] bg-transparent px-3 font-numeric text-base text-[var(--text-primary)]" />
            </div>
            <Fact label={`Hit rate · ${timeframe.label}`}
              value={rate.rate === null ? '—' : `${Math.round(rate.rate * 100)}%`}
              note={rate.sample ? `${rate.over} of ${rate.sample} over` : 'no sample'} />
            <Fact label={`vs ${opponent.abbreviation}`} value={fmt(h2hAverage)}
              note={h2h ? h2hMeetings && h2hMeetings > h2h.length ? `latest ${h2h.length} of ${h2hMeetings} meetings` : `${h2h.length} recorded meeting${h2h.length === 1 ? '' : 's'}` : 'meetings unavailable'} />
          </div>

          <div role="group" aria-label="Timeframe" className="mt-4 flex flex-wrap gap-2">
            {HIT_WINDOWS.map((w) => (
              <button key={w.key} type="button" aria-pressed={windowKey === w.key} onClick={() => setWindowKey(w.key)}
                className={`${chip} font-numeric ${windowKey === w.key ? on : off}`}>{w.label}</button>
            ))}
          </div>
          <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]" data-hit-sample>
            {rate.over} over · {rate.under} under · {rate.push} push · n = {rate.sample}
            {rate.missing ? ` · ${rate.missing} without a published value` : ''}
            {windowGames.length < timeframe.size ? ` · only ${windowGames.length} published game${windowGames.length === 1 ? '' : 's'} available` : ''}
            {dnpGames ? ` · ${dnpGames} DNP excluded` : ''}
          </p>

          <PropChart games={windowGames} prop={prop} line={line} label={meta.label} source={books[prop]?.bookmaker} />

          <SportsbookTable odds={odds ?? null} prop={prop} label={meta.label} selected={books[prop] ?? null}
            onSelect={(row) => {
              setLines((l) => ({ ...l, [prop]: row.line }))
              setBooks((b) => ({ ...b, [prop]: row }))
            }} />
        </div>
      )}
    </section>
  )
}

function Fact({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div>
      <p className="eyebrow">{label}</p>
      <p className="numeric mt-1 text-xl text-[var(--text-primary)]">{value}</p>
      <p className="mt-0.5 font-numeric text-[10px] text-[var(--text-tertiary)]">{note}</p>
    </div>
  )
}

const W = 600, H = 230, TOP = 22, BASE = 180, LEFT = 8, RIGHT = 64

function PropChart({ games, prop, line, label, source }: { games: PropGame[]; prop: PropKey; line: number; label: string; source?: string }) {
  const values = games.map((g) => propValue(g, prop))
  const max = Math.max(line, ...values.map((v) => v ?? 0), 1) * 1.1
  const y = (v: number) => BASE - (v / max) * (BASE - TOP)
  const slot = (W - LEFT - RIGHT) / Math.max(games.length, 1)
  const bar = Math.min(36, slot * 0.6)

  return (
    <figure className="mt-5">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img"
        aria-label={`${label} over the last ${games.length} games against a line of ${line}`}>
        {games.map((game, i) => {
          const v = values[i]
          const cx = LEFT + slot * i + slot / 2
          const result = propResult(v, line)
          const fill = RESULT_FILL[result]
          return (
            <g key={game.gameId} data-result={result}>
              <title>{`${shortDate(game.dateUtc)} vs ${game.opponent ?? '—'}: ${v === null ? 'not published' : v} (${result})`}</title>
              {v !== null && v > 0 ? (
                <rect x={cx - bar / 2} y={y(v)} width={bar} height={BASE - y(v)} rx={4} fill={fill} fillOpacity={0.55} />
              ) : null}
              <text x={cx} y={v === null ? BASE - 6 : y(v) - 6} textAnchor="middle" className="numeric" fontSize={12}
                fill="var(--text-primary)">{v === null ? '—' : v}</text>
              <text x={cx} y={BASE + 18} textAnchor="middle" fontSize={11} fill="var(--text-secondary)">{shortDate(game.dateUtc)}</text>
              <text x={cx} y={BASE + 34} textAnchor="middle" fontSize={11} fill="var(--text-tertiary)">{game.opponent ?? '—'}</text>
            </g>
          )
        })}
        <line x1={LEFT} x2={W - RIGHT} y1={BASE} y2={BASE} stroke="var(--border-color)" />
        <line x1={LEFT} x2={W - RIGHT} y1={y(line)} y2={y(line)} stroke="var(--text-secondary)" strokeDasharray="4 4" data-line />
        <text x={W - RIGHT + 6} y={y(line) + 4} textAnchor="start" fontSize={11} fill="var(--text-secondary)">Line {line}</text>
      </svg>
      <figcaption className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-[var(--text-tertiary)]">
        <span><Swatch color="var(--accent-primary)" /> Over</span>
        <span><Swatch color="var(--accent-loss)" /> Under</span>
        <span><Swatch color="var(--text-tertiary)" /> Push (exactly the line)</span>
        <span>— not published</span>
        <span data-line-source>Line: {source ? `${source} sportsbook line` : 'your custom line'}</span>
      </figcaption>
    </figure>
  )
}

function Swatch({ color }: { color: string }) {
  return <span aria-hidden="true" className="mr-1 inline-block h-2 w-2 rounded-sm align-middle" style={{ background: color, opacity: 0.55 }} />
}

const price = (value: number) => (value > 0 ? `+${value}` : String(value))
const updated = (iso: string | null) => iso
  ? new Date(iso).toLocaleString('en-US', { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'UTC' }) + ' UTC'
  : '—'

const UNAVAILABLE: Record<Extract<PlayerOdds, { status: 'unavailable' }>['reason'], string> = {
  not_published: 'Sportsbook lines have not been published yet.',
  quota_exhausted: 'Sportsbook lines are paused: the odds provider request limit was reached on the last refresh.',
  no_upcoming_market: 'No sportsbook currently lists props for this player\'s next game.',
}

/**
 * Published Over/Under prices for the player's next game, exactly as the
 * provider listed them. Choosing a row moves the chart's line to it; the
 * custom line stays available above. No price is converted or rated.
 */
function SportsbookTable({ odds, prop, label, selected, onSelect }: {
  odds: PlayerOdds | null
  prop: PropKey
  label: string
  selected: SportsbookLine | null
  onSelect: (row: SportsbookLine) => void
}) {
  const rows = odds?.status === 'available' ? odds.lines.filter((l) => l.prop === prop) : []
  return (
    <div className="mt-6 border-t border-[var(--border-color)] pt-4" data-sportsbook-lines>
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-sm">Sportsbook lines · {label}</h3>
        {odds?.status === 'available' ? (
          <p className="font-numeric text-[11px] text-[var(--text-tertiary)]">
            {odds.matchup} · {odds.stale ? 'Stale · ' : ''}published {updated(odds.generatedAt)}
          </p>
        ) : null}
      </div>
      {!odds || odds.status === 'unavailable' ? (
        <p role="status" className="text-xs text-[var(--text-secondary)]">{UNAVAILABLE[odds?.reason ?? 'not_published']}</p>
      ) : !rows.length ? (
        <p role="status" className="text-xs text-[var(--text-secondary)]">No sportsbook lists a {label} line for this player&apos;s next game.</p>
      ) : (
        <>
          {odds.stale ? <p className="mb-2 text-[11px] text-[var(--accent-warn)]">These prices are more than three hours old and may have moved.</p> : null}
          <div className="overflow-x-auto" role="region" aria-label={`${label} sportsbook lines`} tabIndex={0}>
            <table>
              <thead>
                <tr>
                  <th scope="col"><span className="sr-only">Use line</span></th>
                  <th scope="col">Bookmaker</th>
                  <th scope="col" className="numeric text-right">Line</th>
                  <th scope="col" className="numeric text-right">Over</th>
                  <th scope="col" className="numeric text-right">Under</th>
                  <th scope="col" className="text-right">Updated</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const active = selected?.bookmaker === row.bookmaker && selected.line === row.line && selected.prop === row.prop
                  return (
                    <tr key={`${row.bookmaker}-${row.line}`} data-book-row={row.bookmaker}>
                      <td>
                        <button type="button" aria-pressed={active} onClick={() => onSelect(row)}
                          aria-label={`Use ${row.bookmaker} ${label} line ${row.line}`}
                          className={`${chip} min-h-[36px] px-3 ${active ? on : off}`}>{active ? 'In use' : 'Use'}</button>
                      </td>
                      <td className="whitespace-nowrap">{row.bookmaker}</td>
                      <td className="numeric text-right">{row.line}</td>
                      <td className="numeric text-right">{price(row.over)}</td>
                      <td className="numeric text-right">{price(row.under)}</td>
                      <td className="whitespace-nowrap text-right font-numeric text-[11px] text-[var(--text-tertiary)]">{updated(row.lastUpdate)}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <p className="mt-2 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            American odds as listed by each bookmaker via The Odds API. Shown for comparison only; CourtGeek makes no betting recommendation.
          </p>
        </>
      )}
    </div>
  )
}
