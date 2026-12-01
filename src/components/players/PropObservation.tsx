'use client'

import Link from 'next/link'
import { useId, useRef, useState, type KeyboardEvent, type ReactNode } from 'react'

import {
  defaultLine,
  hitRate,
  PROPS,
  propResult,
  propValue,
  RESULT_FILL,
  summarize,
  type PropGame,
  type PropKey,
  type PropResult,
} from '@/lib/propObservation'
import { barColor } from '@/lib/barColor'
import type { PlayerOdds, SportsbookLine } from '@/lib/courtgeekPlayerProps'

/** The most appearances the view shows. */
export const HISTORY_GAMES = 20
/** The ranges a reader can pick; the first is where the view opens. */
export const HISTORY_RANGES = [10, HISTORY_GAMES] as const

export interface PropObservationProps {
  /** Published current-season appearances, oldest first. DNPs excluded. */
  games: PropGame[]
  /** Appearances this season, which may exceed the published rows. */
  completed?: number
  /** The most rows per player the publication carries. */
  windowMax?: number
  dnpGames: number
  opponent: { abbreviation: string; name: string }
  /** Recorded meetings with `opponent`, oldest first; null when unpublished. */
  h2h: PropGame[] | null
  /** All recorded meetings, which may exceed the published `h2h` rows. */
  h2hMeetings?: number
  /** Published sportsbook lines for the player's next game. */
  odds?: PlayerOdds | null
  /** The record's freshness note, rendered by the server. */
  note?: ReactNode
}

const chip = 'inline-flex min-h-[44px] items-center justify-center rounded-md border px-4 text-xs transition-colors'
const on = 'is-selected'
const off = 'border-[var(--border-color)] text-[var(--text-secondary)] hover:border-[var(--border-hover)]'

const fmt = (value: number | null, digits = 1) => (value === null ? '—' : value.toFixed(digits))
const whole = (value: number | null) => (value === null ? '—' : String(Number.isInteger(value) ? value : Number(value.toFixed(1))))
// Eastern, the league's own day: an evening tip is not tomorrow's game.
const shortDate = (iso: string) =>
  new Date(iso).toLocaleDateString('en-US', { month: 'numeric', day: 'numeric', timeZone: 'America/New_York' })
const longDate = (iso: string) =>
  new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'America/New_York' })
const versus = (game: PropGame) =>
  game.opponent === null ? 'opponent unavailable' : game.home === undefined || game.home === null ? game.opponent : `${game.home ? 'vs' : '@'} ${game.opponent}`

/** A shape as well as a colour, and the word for assistive tech. */
const MARK: Record<PropResult, { shape: string; word: string }> = {
  over: { shape: '▲', word: 'over' }, under: { shape: '▼', word: 'under' },
  push: { shape: '■', word: 'push' }, missing: { shape: '–', word: 'no value' },
}

/** What the rows cover, never presenting a cut window as the whole season. */
export function periodLabel(shown: number, completed: number): string {
  if (!shown) return 'No completed appearances this season'
  if (completed > shown) return `Latest ${shown} of ${completed} appearances this season`
  return shown === 1 ? 'The only appearance this season' : `All ${shown} appearances this season`
}

/**
 * The player's game history: the latest 10 or 20 completed appearances, one
 * statistic charted at a time. The bars, summary, game log and line comparison
 * all read the same chosen games, and a short history is shown as it is. All of
 * it is what happened — nothing here is a projection. The game log and the line
 * comparison are closed until asked for.
 */
export function PropObservation({ games, completed, windowMax = HISTORY_GAMES, dnpGames, opponent, h2h, h2hMeetings, odds, note }: PropObservationProps) {
  const [range, setRange] = useState<(typeof HISTORY_RANGES)[number]>(HISTORY_RANGES[0])
  const available = games.slice(-HISTORY_GAMES)
  const rows = available.slice(-range)
  const played = Math.max(completed ?? games.length, available.length)
  const [prop, setProp] = useState<PropKey>('pts')
  const [picked, setPicked] = useState<string | null>(null)
  const [comparing, setComparing] = useState(false)
  const [lines, setLines] = useState<Partial<Record<PropKey, number>>>({})
  // Which sportsbook line, if any, the threshold came from, per prop.
  const [books, setBooks] = useState<Partial<Record<PropKey, SportsbookLine>>>({})
  const lineId = useId()
  const panelId = useId()

  const values = rows.map((g) => propValue(g, prop))
  const summary = summarize(values)
  const line = lines[prop] ?? defaultLine(values)
  const rate = hitRate(values, line)
  const meta = PROPS.find((p) => p.key === prop)!
  // A game picked in the wider range may be outside the narrower one.
  const found = rows.findIndex((g) => g.gameId === picked)
  const selected = found === -1 ? Math.max(0, rows.length - 1) : found
  const h2hAverage = h2h ? summarize(h2h.map((g) => propValue(g, prop))).average : null

  return (
    <section id="prop-observation" aria-labelledby="game-history-title" className="mb-6 scroll-mt-20">
      <div className="flex flex-wrap items-baseline gap-x-2">
        <h2 id="game-history-title" className="text-base">Game history</h2>
        <span className="rounded border border-[var(--border-color)] px-1.5 py-0.5 text-[10px] uppercase tracking-[0.08em] text-[var(--text-secondary)]">Actual results</span>
      </div>
      <p data-history-period className="mt-1 text-xs text-[var(--text-secondary)]">
        {periodLabel(rows.length, played)}.
        {rows.length < Math.min(range, played) && windowMax < range ? ` The current publication carries up to ${windowMax} games per player.` : ''}
        {dnpGames ? ` ${dnpGames} did-not-play ${dnpGames === 1 ? 'game is' : 'games are'} excluded.` : ''}
      </p>
      {note ? <div className="mt-2">{note}</div> : null}

      {!rows.length ? (
        <p role="status" className="card mt-3 p-4 text-sm text-[var(--text-secondary)]">
          No completed games published for this player this season, so there is no history to chart.
        </p>
      ) : (
        <>
          <div className="mt-3 flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:justify-between">
            <div role="group" aria-label="Statistic" className="flex flex-wrap gap-1 [&>*]:flex-auto sm:[&>*]:flex-none">
              {PROPS.map((p) => (
                <button key={p.key} type="button" aria-pressed={prop === p.key} onClick={() => setProp(p.key)}
                  className={`${chip} ${prop === p.key ? on : off}`}>{p.name}</button>
              ))}
            </div>
            <div role="group" aria-label="Games shown" className="flex flex-wrap gap-1 [&>*]:flex-auto sm:[&>*]:flex-none">
              {HISTORY_RANGES.map((size) => (
                <button key={size} type="button" aria-pressed={range === size} onClick={() => setRange(size)}
                  className={`${chip} ${range === size ? on : off}`}>Last {size}</button>
              ))}
            </div>
          </div>

          <div className="card mt-3 p-3 sm:p-4">
            <dl data-history-summary className="tiles [--gap:0.5rem] [--tile:3.75rem]">
              <Fact label="Average" value={fmt(summary.average)} />
              <Fact label="Highest" value={whole(summary.highest)} />
              <Fact label="Lowest" value={whole(summary.lowest)} />
              <Fact label="Sample" value={String(summary.sample)} />
            </dl>
            <p data-history-sample className="mt-1 text-[11px] text-[var(--text-tertiary)]">
              {meta.name} over {summary.sample} {summary.sample === 1 ? 'game' : 'games'} with a published value
              {summary.missing ? `; ${summary.missing} without one ${summary.missing === 1 ? 'is' : 'are'} left out` : ''}.
            </p>

            <Chart key={`${prop}-${range}`} rows={rows} prop={prop} label={meta.name} selected={selected}
              onSelect={(index) => setPicked(rows[index].gameId)} line={comparing ? line : null} />
          </div>

          <details data-game-log className="card mt-3">
            <summary className="min-h-[44px] cursor-pointer px-3 py-3 text-xs text-[var(--accent-info)]">
              Game log · {rows.length} {rows.length === 1 ? 'game' : 'games'}
            </summary>
          <div className="overflow-x-auto" role="region" aria-label="Games, newest first" tabIndex={0}>
            <table data-history-table>
              <caption className="sr-only">Actual results by game, newest first. A dash means the value was not published.</caption>
              <thead>
                <tr>
                  <th scope="col" className="px-1.5 sm:px-3">Date</th>
                  <th scope="col" className="px-1.5 sm:px-3">Opp</th>
                  {(['minutes', ...PROPS.map((p) => p.key)] as const).map((key) => (
                    <th key={key} scope="col" className={`numeric px-1.5 text-right sm:px-3 ${key === prop ? 'text-[var(--text-primary)]' : ''}`}>
                      {key === 'minutes' ? 'MIN' : key.toUpperCase()}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((game, index) => ({ game, index })).reverse().map(({ game, index }) => (
                  <tr key={game.gameId} data-game-row={game.gameId} className={index === selected ? 'bg-[var(--card-hover)]' : undefined}>
                    <td className="whitespace-nowrap px-1.5 sm:px-3">
                      <Link href={`/games/${game.gameId}#player-box-scores`} prefetch={false} aria-label={`${shortDate(game.dateUtc)} box score, ${longDate(game.dateUtc)}`}
                        className="inline-flex min-h-[32px] items-center font-numeric text-xs text-[var(--accent-info)] underline underline-offset-4">
                        {shortDate(game.dateUtc)}
                      </Link>
                    </td>
                    <td className="whitespace-nowrap px-1.5 font-numeric text-xs sm:px-3">{game.opponent === null ? '—' : versus(game)}</td>
                    <td className="numeric px-1.5 text-right sm:px-3">{whole(game.minutes)}</td>
                    {PROPS.map(({ key }) => {
                      const result = comparing && key === prop ? propResult(game[key], line) : null
                      return (
                        <td key={key} className={`numeric whitespace-nowrap px-1.5 text-right sm:px-3 ${key === prop ? 'font-semibold text-[var(--text-primary)]' : ''}`}>
                          {result ? <><span aria-hidden="true" className="mr-0.5 text-[9px]" style={{ color: RESULT_FILL[result] }}>{MARK[result].shape}</span><span className="sr-only">{MARK[result].word} </span></> : null}
                          {whole(game[key])}
                        </td>
                      )
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          </details>

          <div className="mt-3">
            <button type="button" aria-expanded={comparing} aria-controls={panelId} onClick={() => setComparing((open) => !open)}
              className={`${chip} ${comparing ? on : off}`}>
              {comparing ? 'Hide line comparison' : 'Compare with a line'}
            </button>
          </div>
          {comparing ? (
            <div id={panelId} className="card mt-2 p-3 sm:p-4" data-line-comparison>
              <p className="text-xs leading-relaxed text-[var(--text-secondary)]">
                Set your own {meta.name.toLowerCase()} line, or use a sportsbook line. These are counts of past games, not a prediction.
              </p>
              <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3">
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
                <dl className="contents">
                  <Fact label="Games over" value={rate.rate === null ? '—' : `${Math.round(rate.rate * 100)}%`}
                    note={rate.sample ? `${rate.over} of ${rate.sample} past games` : 'no sample'} />
                  <Fact label={`Average vs ${opponent.abbreviation}`} value={fmt(h2hAverage)}
                    note={h2h ? h2hMeetings && h2hMeetings > h2h.length ? `latest ${h2h.length} of ${h2hMeetings} meetings` : `${h2h.length} recorded meeting${h2h.length === 1 ? '' : 's'}` : 'meetings unavailable'} />
                </dl>
              </div>
              <p data-hit-sample className="mt-2 text-[11px] text-[var(--text-tertiary)]">
                {rate.over} over · {rate.under} under · {rate.push} push · n = {rate.sample}
                {rate.missing ? ` · ${rate.missing} without a published value` : ''}
              </p>
              <SportsbookTable odds={odds ?? null} prop={prop} label={meta.label} selected={books[prop] ?? null}
                onSelect={(row) => {
                  setLines((l) => ({ ...l, [prop]: row.line }))
                  setBooks((b) => ({ ...b, [prop]: row }))
                }} />
              <p data-line-source className="mt-2 text-[11px] text-[var(--text-tertiary)]">
                Chart line: {books[prop] ? `${books[prop]!.bookmaker} sportsbook line` : lines[prop] === undefined ? 'starts at the average of the games shown' : 'your custom line'}
              </p>
            </div>
          ) : null}
        </>
      )}
    </section>
  )
}

function Fact({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="min-w-0">
      <dt className="eyebrow">{label}</dt>
      <dd className="numeric mt-0.5 text-xl text-[var(--text-primary)]">{value}</dd>
      {note ? <dd className="font-numeric text-[10px] text-[var(--text-tertiary)]">{note}</dd> : null}
    </div>
  )
}

const PLOT = 132

/**
 * One bar per game, oldest first; the chosen one is outlined. The bars are one tab stop: arrows,
 * Home and End move between games, and the chosen game is read out below. The
 * table carries the same values for anyone the bars do not serve.
 */
function Chart({ rows, prop, label, selected, onSelect, line }: {
  rows: PropGame[]
  prop: PropKey
  label: string
  selected: number
  onSelect: (index: number) => void
  /** Drawn only while comparing. */
  line: number | null
}) {
  const refs = useRef<Array<HTMLButtonElement | null>>([])
  const values = rows.map((g) => propValue(g, prop))
  const max = Math.max(line ?? 0, ...values.map((v) => v ?? 0), 1)
  const height = (v: number) => Math.round((v / max) * (PLOT - 18))
  // The highest game, which a comparison line above every bar must not hide.
  const peak = Math.max(...values.map((v) => v ?? 0), 0)
  const game = rows[selected]
  const value = values[selected]

  const move = (event: KeyboardEvent) => {
    const next = event.key === 'ArrowLeft' ? selected - 1 : event.key === 'ArrowRight' ? selected + 1
      : event.key === 'Home' ? 0 : event.key === 'End' ? rows.length - 1 : null
    if (next === null) return
    event.preventDefault()
    const index = Math.min(rows.length - 1, Math.max(0, next))
    onSelect(index)
    refs.current[index]?.focus()
  }

  return (
    <figure className="mt-3">
      <div className="relative">
        <div role="group" aria-label={`${label} by game, oldest first. Use the arrow keys to move between games.`}
          onKeyDown={move} className="flex items-stretch gap-[2px] sm:gap-1" style={{ height: PLOT }}>
          {rows.map((row, index) => {
            const v = values[index]
            const active = index === selected
            const result = line === null ? null : propResult(v, line)
            return (
              <button key={row.gameId} type="button" ref={(node) => { refs.current[index] = node }}
                data-bar={row.gameId} data-result={result ?? undefined} tabIndex={active ? 0 : -1} aria-pressed={active}
                aria-label={`${longDate(row.dateUtc)} ${versus(row)}: ${v === null ? 'not published' : `${whole(v)} ${label.toLowerCase()}`}${result && result !== 'missing' ? `, ${MARK[result].word} ${line}` : ''}`}
                onClick={() => onSelect(index)} onMouseEnter={() => onSelect(index)}
                className="group flex min-w-0 max-w-[44px] flex-1 flex-col items-center justify-end rounded-sm focus-visible:outline-offset-0">
                <span aria-hidden="true" className={`numeric mb-0.5 whitespace-nowrap text-[9px] leading-none ${active ? 'text-[var(--text-primary)]' : 'invisible text-[var(--text-secondary)] sm:visible'}`}>
                  {v === null ? '—' : whole(v)}
                </span>
                {v === null
                  ? <span aria-hidden="true" className="block h-3 w-full rounded-t-sm border border-dashed border-[var(--text-tertiary)]" />
                  : <span aria-hidden="true" className="block w-full rounded-t-sm"
                      style={{ height: Math.max(2, height(v)), background: barColor(v, peak), boxShadow: active ? 'inset 0 0 0 2px var(--text-primary)' : undefined }} />}
              </button>
            )
          })}
        </div>
        {line !== null ? (
          <span aria-hidden="true" data-line className="pointer-events-none absolute inset-x-0 border-t border-dashed border-[var(--text-primary)]"
            style={{ bottom: height(line) }} />
        ) : null}
      </div>
      {line !== null ? (
        <div aria-hidden="true" className="mt-1 flex gap-[2px] sm:gap-1">
          {values.map((v, index) => {
            const result = propResult(v, line)
            return <span key={rows[index].gameId} className="min-w-0 max-w-[44px] flex-1 text-center text-[9px] leading-none" style={{ color: RESULT_FILL[result] }}>{MARK[result].shape}</span>
          })}
        </div>
      ) : null}
      <div aria-hidden="true" className="mt-1 flex justify-between font-numeric text-[10px] text-[var(--text-tertiary)]">
        <span>{shortDate(rows[0].dateUtc)}</span>
        {rows.length > 1 ? <span>{shortDate(rows[rows.length - 1].dateUtc)}</span> : null}
      </div>
      {/* Under 640px a bar can be narrower than a finger: these do the same job. */}
      <div className="mt-2 flex gap-2 sm:hidden">
        {([['Previous game', selected - 1, selected === 0], ['Next game', selected + 1, selected === rows.length - 1]] as const).map(([text, index, disabled]) => (
          <button key={text} type="button" disabled={disabled} onClick={() => onSelect(index)} data-step
            className="min-h-[44px] flex-1 rounded-md border border-[var(--border-color)] px-3 text-xs text-[var(--text-primary)] disabled:text-[var(--text-tertiary)]">
            {text}
          </button>
        ))}
      </div>
      <figcaption className="mt-2">
        <p data-selected-readout aria-live="polite" className="text-xs text-[var(--text-secondary)]">
          <span className="text-[var(--text-primary)]">{longDate(game.dateUtc)} {versus(game)}</span>
          {' · '}{value === null ? `${label} not published` : `${whole(value)} ${label.toLowerCase()}`}
          {' · '}{game.minutes === null ? 'minutes not published' : `${whole(game.minutes)} min`}
        </p>
        {line !== null ? (
          <p className="mt-1 flex flex-wrap gap-x-3 text-[11px] text-[var(--text-tertiary)]">
            <span>Dashed line: {line}</span>
            {(['over', 'under', 'push'] as const).map((result) => (
              <span key={result}><span aria-hidden="true" className="mr-1" style={{ color: RESULT_FILL[result] }}>{MARK[result].shape}</span>{MARK[result].word}</span>
            ))}
          </p>
        ) : null}
      </figcaption>
    </figure>
  )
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
                          className={`${chip} min-h-[36px] whitespace-nowrap px-3 ${active ? on : off}`}>{active ? 'In use' : 'Use'}</button>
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
