import Link from 'next/link'
import type { ReactNode } from 'react'

import { LiveBadge } from '@/components/live/LiveBadge'
import { TeamLogo } from '@/components/primitives/TeamLogo'
import { periodLabel } from '@/lib/espnLive'
import { STATUS_LABEL, type GameStatus } from '@/lib/gameStatus'
import { cn } from '@/lib/utils'

export interface ScoreboardSide {
  /** Short code, or the name where a side has none. */
  abbreviation: string
  name: string
  logo?: string | null
  /** The team page, only for a current franchise. */
  href?: string | null
  /** A caption under the name, such as a record. */
  record?: string
}

export type Sides<T> = { away: T; home: T }

/**
 * The matchup in one compact table: away over home, points by period where they
 * are published, and the score. A score that is not known is a dash. The state
 * is always a word.
 */
export function Scoreboard({ away, home, status, clock, score = null, periods = null, running = false, detail }: Sides<ScoreboardSide> & {
  status: GameStatus
  /** Period and clock while live. */
  clock?: string
  score?: Sides<number | null> | null
  periods?: Sides<number[]> | null
  /** Adds the running score after each period. */
  running?: boolean
  detail?: ReactNode
}) {
  const count = periods ? Math.max(periods.away.length, periods.home.length) : 0
  const columns = Array.from({ length: count }, (_, i) => i)
  const final = status === 'final' && score?.away != null && score.home != null
  const sum = (values: number[], upTo: number) => values.slice(0, upTo + 1).reduce((a, b) => a + b, 0)
  const sides = [['away', away], ['home', home]] as const

  return (
    <div className="card p-2 sm:p-4" data-scoreboard data-status={status}>
      <div className="mb-1 flex min-h-[24px] flex-wrap items-center justify-between gap-x-3 gap-y-1 px-1">
        <p role="status" className="flex items-center gap-2" data-game-status>
          {status === 'live' ? <LiveBadge /> : (
            <span className={cn('text-[11px] font-semibold uppercase tracking-[0.08em]',
              status === 'postponed' || status === 'unconfirmed' ? 'text-[var(--accent-warn)]' : 'text-[var(--text-primary)]')}>
              {STATUS_LABEL[status]}
            </span>
          )}
          {clock ? <span className="font-numeric text-xs text-[var(--text-primary)]">{clock}</span> : null}
        </p>
        {detail ? <p className="font-numeric text-[11px] text-[var(--text-secondary)]">{detail}</p> : null}
      </div>
      <div className="overflow-x-auto" tabIndex={count ? 0 : undefined} role={count ? 'region' : undefined} aria-label={count ? 'Score by period' : undefined}>
        <table>
          <caption className="sr-only">{`${away.name} at ${home.name}, ${STATUS_LABEL[status]}`}</caption>
          <thead>
            <tr>
              <th scope="col" className="px-1">Team</th>
              {columns.map((i) => <th key={i} scope="col" className="numeric w-7 px-0.5 text-right sm:w-12">{periodLabel(i + 1)}</th>)}
              <th scope="col" className="numeric w-14 px-1 text-right sm:w-20">Score</th>
            </tr>
          </thead>
          <tbody>
            {sides.map(([key, side]) => {
              const points = score?.[key] ?? null
              const lost = final && points! < score![key === 'away' ? 'home' : 'away']!
              const name = (
                <>
                  <TeamLogo logo={side.logo} abbreviation={side.abbreviation} name={side.name} size={28} decorative />
                  <span className={cn('min-w-0 break-words text-sm', lost ? 'text-[var(--text-secondary)]' : 'text-[var(--text-primary)]')}>
                    <span className="sm:hidden" aria-hidden="true">{side.abbreviation}</span>
                    <span className="sr-only sm:not-sr-only">{side.name}</span>
                  </span>
                </>
              )
              return (
                <tr key={key} data-side={key}>
                  <th scope="row" className="px-1 py-1 text-left font-normal normal-case tracking-normal">
                    {side.href ? (
                      <Link prefetch={false} href={side.href} className="inline-flex min-h-[44px] max-w-full items-center gap-2 hover:underline">{name}</Link>
                    ) : <span className="inline-flex min-h-[44px] max-w-full items-center gap-2">{name}</span>}
                    <span className="block text-[10px] text-[var(--text-tertiary)]">{key === 'home' ? 'Home' : 'Away'}{side.record ? ` · ${side.record}` : ''}</span>
                  </th>
                  {columns.map((i) => <td key={i} className="numeric px-0.5 text-right text-xs">{periods![key][i] ?? '—'}</td>)}
                  <td className={cn('numeric px-1 text-right text-2xl', lost ? 'text-[var(--text-secondary)]' : 'font-semibold text-[var(--text-primary)]')}
                    data-score={points ?? 'pending'}>
                    {points ?? '—'}
                    {final && !lost ? <span className="sr-only"> winner</span> : null}
                  </td>
                </tr>
              )
            })}
            {running && periods ? (
              <tr data-running-score>
                <th scope="row" className="px-1 py-1 text-left text-[10px] font-normal normal-case text-[var(--text-tertiary)]">Running score</th>
                {columns.map((i) => (
                  // Away over home on a phone, like the rows above; one line from `sm`.
                  <td key={i} className="numeric px-0.5 text-right text-[10px] text-[var(--text-tertiary)]">
                    <span className="block sm:inline">{sum(periods.away, i)}</span>
                    <span className="sr-only sm:not-sr-only">–</span>
                    <span className="block sm:inline">{sum(periods.home, i)}</span>
                  </td>
                ))}
                <td />
              </tr>
            ) : null}
          </tbody>
        </table>
      </div>
    </div>
  )
}
