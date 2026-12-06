import Link from 'next/link'

import { PlayerHeadshot } from '@/components/players/PlayerHeadshot'
import { etStamp } from '@/components/predictions/format'
import { Figure, hasNoEstimate, LABEL, percent, withheldNotes, type ProjectionRow } from '@/components/predictions/ProjectionTable'
import type { DisplayContext } from '@/lib/athleteIdentity'
import { LATE, STATS } from '@/lib/betaForecastSchema'
import { cn } from '@/lib/utils'

/**
 * Published player estimates, one card per player: points, rebounds and assists
 * first, minutes beneath them. Every figure is the artifact's own, with its 80%
 * range, and each card keeps the game and issue time the figures belong to.
 */
export function ProjectionCards({ rows, label, now, photoContext = null, columns, issuedAbove = true }: {
  rows: ProjectionRow[]
  label: string
  /** Null until the page has mounted, so nothing is called started before then. */
  now: number | null
  /** The photo approval that covers this surface; without one, cards show initials. */
  photoContext?: DisplayContext | null
  /** Narrower cards, for a column beside other content. */
  columns?: 'narrow'
  /** Whether the shared issue time is stated above the cards. */
  issuedAbove?: boolean
}) {
  // Every card in this list was issued at the same instant: say it once, above
  // the cards. Cards keep their own time when the issue times differ.
  const issues = new Set(rows.map(({ game }) => game.timing.issued_at_utc))
  const shared = issues.size === 1 ? [...issues][0] : null
  return (
    <>
    {shared && issuedAbove ? <p data-shared-issue className="mb-2 font-numeric text-[11px] text-[var(--text-tertiary)]">Issued {etStamp(shared)}</p> : null}
    <ul aria-label={label} data-projection-cards className={cn('grid gap-2', columns === 'narrow'
      ? 'grid-cols-[repeat(auto-fill,minmax(min(100%,14rem),1fr))]' : 'grid-cols-[repeat(auto-fill,minmax(min(100%,16rem),1fr))]')}>
      {rows.map(({ player: p, game: g }) => {
        const late = g.timing.mode === LATE
        const started = now !== null && Date.parse(g.tipoff_utc) <= now
        return (
          <li key={`${g.game_id}-${p.athlete_id}`} data-testid={`player-${p.athlete_id}`} className="card flex min-w-0 flex-col p-3">
            <div className="flex items-start gap-2.5">
              <PlayerHeadshot identity={{ provider: 'espn', id: p.athlete_id }} name={p.name} context={photoContext} />
              <div className="min-w-0 flex-1">
                <h3>
                  <Link href={`/players/espn/${p.athlete_id}?from=${g.game_id}`} prefetch={false}
                    className="inline-flex min-h-[24px] max-w-full items-center text-sm font-medium text-[var(--text-primary)] hover:text-[var(--accent-brand)]">
                    <span className="min-w-0 break-words">{p.name}</span>
                  </Link>
                </h3>
                <p className="text-[11px] leading-snug text-[var(--text-secondary)]">{p.team} vs {p.opponent} · {etStamp(g.tipoff_utc)}</p>
              </div>
            </div>
            {/* Pushed down, so figures line up across a row of cards. */}
            <dl className="mt-auto grid grid-cols-3 gap-x-1 pt-2.5 text-center">
              {STATS.map((s) => (
                <div key={s} data-testid={`${s}-${p.athlete_id}`} className="min-w-0 rounded-md bg-[var(--selected-bg)] px-1 py-1.5">
                  <dt className="eyebrow">{LABEL[s]}</dt>
                  <dd className="numeric [&>span:first-child]:text-xl"><Figure cell={p.stats[s]} id={`${s}-${p.athlete_id}`} /></dd>
                </div>
              ))}
            </dl>
            <dl className="mt-2 flex flex-wrap justify-between gap-x-3 gap-y-0.5 text-[11px] text-[var(--text-tertiary)]">
              <div data-testid={`min-${p.athlete_id}`} className="flex flex-wrap items-baseline gap-x-1">
                <dt>Est. minutes</dt>
                <dd className="numeric flex flex-wrap items-baseline gap-x-1 [&>span]:!inline [&>span:first-child]:!text-xs"><Figure cell={p.minutes} id={`min-${p.athlete_id}`} /></dd>
              </div>
              <div data-testid={`part-${p.athlete_id}`} className="flex items-baseline gap-x-1">
                <dt>Chance of playing</dt>
                <dd className="numeric text-xs text-[var(--text-primary)]">{percent(p.participation)}</dd>
              </div>
            </dl>
            {withheldNotes(p).map((text) => <p key={text} data-withheld className="mt-1 text-[11px] leading-snug text-[var(--text-secondary)]">{text}</p>)}
            {/* A shared issue time is stated above the list; a card repeats it only to warn. */}
            {hasNoEstimate(p) || late || started || shared === null ? (
              <p data-testid={`status-${p.athlete_id}`} className={cn('mt-1.5 border-t border-[var(--border-color)] pt-1.5 text-[10px] leading-snug', late || started ? 'text-[var(--accent-warn)]' : 'text-[var(--text-tertiary)]')}>
                {hasNoEstimate(p) ? 'No estimate · ' : ''}{shared === null || late ? `${late ? 'Issued after tip-off' : 'Issued'} ${etStamp(g.timing.issued_at_utc)}` : ''}{started ? `${shared === null || late ? ' · ' : ''}Game started` : ''}
              </p>
            ) : null}
          </li>
        )
      })}
    </ul>
    </>
  )
}
