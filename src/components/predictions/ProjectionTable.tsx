import Link from 'next/link'
import { Fragment } from 'react'
import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'

import { SidewaysScroll } from '@/components/primitives/SidewaysScroll'
import { INTERVAL_LABEL, STATS, type Cell, type IntervalLevel, type PublicGame, type PublicPlayer, type Stat } from '@/lib/betaForecastSchema'
import { cellRange, withheldReason } from '@/lib/playerProjection'
import { cn } from '@/lib/utils'

export type ProjectionSortKey = 'name' | 'part' | 'min' | Stat
export interface ProjectionRow { player: PublicPlayer; game: PublicGame }

export const LABEL: Record<Stat, string> = { pts: 'PTS', reb: 'REB', ast: 'AST' }
export const percent = (value: number | null) => (value === null ? '—' : `${Math.round(value * 100)}%`)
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

export function Figure({ cell, id }: { cell: Cell; id: string }) {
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
 * One team's published player estimates on a game page, as a table. Every figure
 * is the artifact's own; the 80% range sits under it. Chance of playing and
 * minutes have their own columns from `sm` and sit under the name on a phone.
 * The page states the issue time once, above the tables.
 */
export function ProjectionTable({ rows, caption }: { rows: ProjectionRow[]; caption: string }) {
  const head = (text: string, className: string) => (
    <th scope="col" className={cn('px-0.5 text-right sm:px-1.5', className)}>{text}</th>
  )

  return (
    <SidewaysScroll label="Player projections table" className="card">
      <table data-projection-table className="min-w-[17.5rem] table-fixed sm:min-w-[32rem] lg:min-w-[40rem]">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            <th scope="col" className="px-2 text-left">Player</th>
            {head('Chance of playing', 'hidden w-20 whitespace-normal sm:table-cell lg:w-24')}
            {head('MIN', 'hidden w-[4.5rem] sm:table-cell lg:w-24')}
            {STATS.map((s) => <Fragment key={s}>{head(LABEL[s], 'w-[3.625rem] sm:w-[4.5rem] lg:w-24')}</Fragment>)}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ player: p, game: g }) => {
            const minutes = cellRange(p.minutes)
            const notes = withheldNotes(p)
            return (
              <tr key={`${g.game_id}-${p.athlete_id}`} data-testid={`player-${p.athlete_id}`}>
                <th scope="row" className="px-2 py-1.5 text-left align-top font-normal normal-case tracking-normal">
                  <Link href={`/players/espn/${p.athlete_id}?from=${g.game_id}`} prefetch={false}
                    className="inline-flex min-h-[24px] max-w-full flex-wrap items-center gap-1.5 text-[13px] font-medium text-[var(--text-primary)] hover:text-[var(--accent-brand)]">
                    <PlayerHeadshot identity={{ provider: 'espn', id: p.athlete_id }} name={p.name} context={null} />
                    <span className="min-w-0 break-words">{p.name}</span>
                  </Link>
                  <span className="block text-[10px] leading-snug text-[var(--text-tertiary)]">
                    {p.team} vs {p.opponent}
                  </span>
                  <span className="block font-numeric text-[10px] leading-snug text-[var(--text-secondary)] sm:hidden" data-compact-minutes>
                    Chance of playing {percent(p.participation)} · MIN {one(p.minutes.value)}{minutes ? ` (${one(minutes.lower)}–${one(minutes.upper)})` : ''}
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
      Chance of playing is estimated separately.
    </p>
  )
}
