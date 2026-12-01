import Link from 'next/link'

import { etStamp } from '@/components/predictions/format'
import { Figure, hasNoEstimate, LABEL, percent, withheldNotes, type ProjectionRow } from '@/components/predictions/ProjectionTable'
import { LATE, STATS } from '@/lib/betaForecastSchema'
import { cn } from '@/lib/utils'

/**
 * Published player estimates, one card per player. Every figure is the
 * artifact's own, with its 80% range under it, and each card keeps the game and
 * issue time the figures belong to.
 */
export function ProjectionCards({ rows, label, now }: {
  rows: ProjectionRow[]
  label: string
  /** Null until the page has mounted, so nothing is called started before then. */
  now: number | null
}) {
  return (
    <ul aria-label={label} data-projection-cards className="grid grid-cols-[repeat(auto-fill,minmax(min(100%,17rem),1fr))] gap-2">
      {rows.map(({ player: p, game: g }) => {
        const late = g.timing.mode === LATE
        const started = now !== null && Date.parse(g.tipoff_utc) <= now
        return (
          <li key={`${g.game_id}-${p.athlete_id}`} data-testid={`player-${p.athlete_id}`} className="card flex min-w-0 flex-col p-3">
            <div className="flex items-start justify-between gap-2">
              <h3 className="min-w-0">
                <Link href={`/players/espn/${p.athlete_id}?from=${g.game_id}`} prefetch={false}
                  className="inline-flex min-h-[24px] max-w-full items-center text-sm font-medium text-[var(--text-primary)] hover:text-[var(--accent-brand)]">
                  <span className="min-w-0 break-words">{p.name}</span>
                </Link>
              </h3>
              <p data-testid={`part-${p.athlete_id}`} className="shrink-0 text-right text-[10px] text-[var(--text-tertiary)]">
                Plays <span className="numeric text-[13px] text-[var(--text-primary)]">{percent(p.participation)}</span>
              </p>
            </div>
            <p className="text-[10px] leading-snug text-[var(--text-tertiary)]">{p.team} vs {p.opponent} · {etStamp(g.tipoff_utc)}</p>
            <p data-testid={`status-${p.athlete_id}`} className={cn('text-[10px] leading-snug', late || started ? 'text-[var(--accent-warn)]' : 'text-[var(--text-secondary)]')}>
              {hasNoEstimate(p) ? 'No estimate · ' : ''}{late ? 'Issued after tip-off' : 'Issued'} {etStamp(g.timing.issued_at_utc)}{started ? ' · Game started' : ''}
            </p>
            {/* Pushed to the bottom, so figures line up across a row of cards. */}
            <dl className="mt-auto grid grid-cols-[repeat(auto-fit,minmax(3.5rem,1fr))] gap-x-1 gap-y-2 pt-2 text-center">
              {([['min', 'MIN', p.minutes], ...STATS.map((s) => [s, LABEL[s], p.stats[s]] as const)] as const).map(([key, name, cell]) => (
                <div key={key} data-testid={`${key}-${p.athlete_id}`} className="min-w-0 border-t border-[var(--border-color)] pt-1.5">
                  <dt className="eyebrow">{name}</dt>
                  <dd className="numeric mt-0.5"><Figure cell={cell} id={`${key}-${p.athlete_id}`} /></dd>
                </div>
              ))}
            </dl>
            {withheldNotes(p).map((text) => <p key={text} data-withheld className="mt-1 text-[10px] leading-snug text-[var(--text-tertiary)]">{text}</p>)}
          </li>
        )
      })}
    </ul>
  )
}
