import Link from 'next/link'
import { Fragment } from 'react'

import { SidewaysScroll } from '@/components/primitives/SidewaysScroll'
import { etStamp } from '@/components/predictions/format'
import { INTERVAL_LABEL, LATE, STATS, type Cell, type IntervalLevel, type PublicGame, type PublicPlayer, type Stat } from '@/lib/betaForecastSchema'
import { cellRange, withheldReason } from '@/lib/playerProjection'
import { cn } from '@/lib/utils'

export type ProjectionSortKey = 'name' | 'part' | 'min' | Stat
export interface ProjectionRow { player: PublicPlayer; game: PublicGame }

const LABEL: Record<Stat, string> = { pts: 'PTS', reb: 'REB', ast: 'AST' }
const SPOKEN: Record<ProjectionSortKey, string> = {
  name: 'player name', part: 'chance of playing', min: 'expected minutes', pts: 'points', reb: 'rebounds', ast: 'assists',
}
const percent = (value: number | null) => (value === null ? '—' : `${Math.round(value * 100)}%`)
const one = (value: number | null) => (value === null ? '—' : value.toFixed(1))

export const hasNoEstimate = (p: PublicPlayer) =>
  p.participation === null && p.minutes.value === null && STATS.every((s) => p.stats[s].value === null)

const participationReason = (p: PublicPlayer) => withheldReason(p.reasons.find((r) => r.startsWith('participation')))

/** Every missing figure of one player, grouped by reason, in words. */
export function withheldNotes(p: PublicPlayer): string[] {
  const reasons = new Map<string, string[]>()
  const add = (label: string, reason: string) => reasons.set(reason, [...(reasons.get(reason) ?? []), label])
  if (p.participation === null) add('Chance', participationReason(p))
  if (p.minutes.value === null) add('MIN', withheldReason(p.minutes.reason))
  for (const s of STATS) if (p.stats[s].value === null) add(LABEL[s], withheldReason(p.stats[s].reason))
  return [...reasons].map(([reason, labels]) => (labels.length === 5 ? reason : `${labels.join(', ')}: ${reason}`))
}

/** All published levels, kept one hover away from the 80% range shown. */
function levels(cell: Cell): string | undefined {
  const iv = cell.intervals
  if (!iv || iv.status !== 'predicted') return undefined
  const all = (Object.keys(INTERVAL_LABEL) as IntervalLevel[])
    .map((l) => `${INTERVAL_LABEL[l]} ${one(iv.levels[l].lower)}–${one(iv.levels[l].upper)}`).join(' · ')
  return `Nominal ranges, if the player appears: ${all}`
}

function Figure({ cell, id }: { cell: Cell; id: string }) {
  const range = cellRange(cell)
  if (cell.value === null) {
    return <><span className="text-[var(--text-tertiary)]">—</span><span className="sr-only"> {withheldReason(cell.reason)}</span></>
  }
  return (
    <>
      <span className="text-[13px] font-semibold text-[var(--text-primary)]">{one(cell.value)}</span>
      {range ? (
        <span data-testid={`range-${id}`} title={levels(cell)} className="block whitespace-nowrap text-[10px] text-[var(--text-tertiary)]">
          {one(range.lower)}–{one(range.upper)}
        </span>
      ) : null}
    </>
  )
}

/**
 * Published player estimates as one table. Every figure is the artifact's own;
 * the 80% range sits under it. Chance of playing and minutes have their own
 * columns from `sm` and sit under the name on a phone.
 */
export function ProjectionTable({ rows, caption, showGame = true, now = null, sort, onSort }: {
  rows: ProjectionRow[]
  caption: string
  showGame?: boolean
  /** Null until the page has mounted, so nothing is called started before then. */
  now?: number | null
  sort?: { key: ProjectionSortKey; descending: boolean }
  onSort?: (key: ProjectionSortKey) => void
}) {
  const head = (key: ProjectionSortKey, text: string, className: string, left = false) => {
    const active = sort?.key === key
    return (
      <th scope="col" className={cn(left ? 'px-2 text-left' : 'px-0.5 text-right sm:px-1.5', className)}
        aria-sort={!onSort ? undefined : active ? (sort!.descending ? 'descending' : 'ascending') : 'none'}>
        {onSort ? (
          <button type="button" aria-label={`${text}: sort by ${SPOKEN[key]}`} data-testid={`sort-${key}`} onClick={() => onSort(key)}
            className={cn('inline-flex min-h-[36px] w-full items-center gap-0.5 uppercase', !left && 'justify-end',
              active ? 'text-[var(--selected-text)]' : 'hover:text-[var(--text-primary)]')}>
            {text}<span aria-hidden="true" className="w-2 text-[9px]">{active ? (sort!.descending ? '↓' : '↑') : ''}</span>
          </button>
        ) : text}
      </th>
    )
  }

  return (
    <SidewaysScroll label="Player projections table" className="card">
      <table data-projection-table className="min-w-[17.5rem] table-fixed sm:min-w-[32rem] lg:min-w-[40rem]">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            {head('name', 'Player', '', true)}
            {head('part', 'Plays', 'hidden w-16 sm:table-cell lg:w-20')}
            {head('min', 'MIN', 'hidden w-[4.5rem] sm:table-cell lg:w-24')}
            {STATS.map((s) => <Fragment key={s}>{head(s, LABEL[s], 'w-[3.625rem] sm:w-[4.5rem] lg:w-24')}</Fragment>)}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ player: p, game: g }) => {
            const empty = hasNoEstimate(p)
            const late = g.timing.mode === LATE
            const started = now !== null && Date.parse(g.tipoff_utc) <= now
            const minutes = cellRange(p.minutes)
            const notes = withheldNotes(p)
            return (
              <tr key={`${g.game_id}-${p.athlete_id}`} data-testid={`player-${p.athlete_id}`}>
                <th scope="row" className="px-2 py-1.5 text-left align-top font-normal normal-case tracking-normal">
                  <Link href={`/players/espn/${p.athlete_id}?from=${g.game_id}`} prefetch={false}
                    className="inline-flex min-h-[24px] max-w-full items-center text-[13px] font-medium text-[var(--text-primary)] hover:text-[var(--accent-brand)]">
                    <span className="min-w-0 break-words">{p.name}</span>
                  </Link>
                  <span className="block text-[10px] leading-snug text-[var(--text-tertiary)]">
                    {p.team} vs {p.opponent}{showGame ? ` · ${etStamp(g.tipoff_utc)}` : ''}
                  </span>
                  {/* One game's table states its issue time above, once. */}
                  {showGame ? (
                    <span data-testid={`status-${p.athlete_id}`} className={cn('block text-[10px] leading-snug', late || started ? 'text-[var(--accent-warn)]' : 'text-[var(--text-secondary)]')}>
                      {empty ? 'No estimate · ' : ''}{late ? 'Issued after tip-off' : 'Issued'} {etStamp(g.timing.issued_at_utc)}{started ? ' · Game started' : ''}
                    </span>
                  ) : null}
                  <span className="block font-numeric text-[10px] leading-snug text-[var(--text-secondary)] sm:hidden" data-compact-minutes>
                    Plays {percent(p.participation)} · MIN {one(p.minutes.value)}{minutes ? ` (${one(minutes.lower)}–${one(minutes.upper)})` : ''}
                  </span>
                  {notes.map((text) => <span key={text} data-withheld className="block text-[10px] leading-snug text-[var(--text-tertiary)]">{text}</span>)}
                </th>
                <td data-testid={`part-${p.athlete_id}`} className="numeric hidden px-0.5 py-1.5 text-right align-top text-[13px] sm:table-cell sm:px-1.5">
                  {percent(p.participation)}
                </td>
                <td data-testid={`min-${p.athlete_id}`} className="numeric hidden px-0.5 py-1.5 text-right align-top sm:table-cell sm:px-1.5">
                  <Figure cell={p.minutes} id={`min-${p.athlete_id}`} />
                </td>
                {STATS.map((s) => (
                  <td key={s} data-testid={`${s}-${p.athlete_id}`} className="numeric px-0.5 py-1.5 text-right align-top sm:px-1.5">
                    <Figure cell={p.stats[s]} id={`${s}-${p.athlete_id}`} />
                  </td>
                ))}
              </tr>
            )
          })}
        </tbody>
      </table>
    </SidewaysScroll>
  )
}

/** Whether any of these estimates was published with a range. Older publications carry none. */
export const hasRanges = (players: ReadonlyArray<PublicPlayer>) =>
  players.some((p) => [p.minutes, ...STATS.map((s) => p.stats[s])].some((cell) => cellRange(cell)))

/** The conditioning that travels with every estimate. */
export function ProjectionConditions({ ranges }: { ranges: boolean }) {
  return (
    <p data-conditions className="text-[11px] leading-relaxed text-[var(--text-tertiary)]">
      MIN, PTS, REB and AST assume the player appears and are not reduced for the chance of sitting out; MIN is a median.{' '}
      {ranges
        ? 'The smaller figures are nominal 80% ranges, not a measured or guaranteed figure.'
        : 'These estimates were published without ranges, so how far a result may fall from them is not stated.'}{' '}
      &ldquo;Plays&rdquo; is the estimated chance of appearing.
    </p>
  )
}
