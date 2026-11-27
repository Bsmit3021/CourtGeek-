'use client'

import { UNAVAILABLE_TEXT, type ForecastSignal } from '@/lib/forecastSignal'
import { PROPS, type PropKey } from '@/lib/propObservation'
import { cn } from '@/lib/utils'

/**
 * One row's verdict, in one control.
 *
 * **Colour never carries the verdict alone.** Each state prints its own word
 * — OVER, UNDER, PASS, or the reason it has none — so the pill reads the same
 * to a colourblind reader, in forced-colours mode, and in a screenshot. The
 * green and red are the semantic accents, which clear 4.5:1 on the card
 * colour; the muted state is a neutral surface with secondary ink.
 *
 * **It cannot show a probability it was not given.** `signal.probability` is
 * non-null only for a validated, calibrated direction, so there is no code
 * path here that turns a historical hit rate into a percentage. Today every
 * row arrives `unavailable` and the pill says why — see `forecastSignal.ts`.
 */
export function ActionPill({ signal, stat, expanded, onToggle, controls }: {
  signal: ForecastSignal
  stat: PropKey
  expanded: boolean
  onToggle: () => void
  controls: string
}) {
  const label = PROPS.find((p) => p.key === stat)?.label ?? stat.toUpperCase()
  const pct = signal.probability === null ? null : `${Math.round(signal.probability * 100)}%`

  const tone =
    signal.direction === 'over'
      ? 'border-[var(--accent-primary)] bg-[color-mix(in_srgb,var(--accent-primary)_18%,transparent)] text-[var(--accent-primary)]'
      : signal.direction === 'under'
      ? 'border-[var(--accent-loss)] bg-[color-mix(in_srgb,var(--accent-loss)_18%,transparent)] text-[var(--accent-loss)]'
      : 'border-[var(--border-color)] bg-[var(--muted-bg)] text-[var(--text-secondary)]'

  // The accessible name is the full sentence, so a screen reader is never
  // handed "OVER 27.5" with the stat and the state left to the eye.
  const spoken =
    signal.direction === 'over' || signal.direction === 'under'
      ? `${signal.direction === 'over' ? 'Over' : 'Under'} ${signal.threshold?.toFixed(1)} ${label}, ${pct} calibrated probability`
      : signal.direction === 'pass'
      ? `Pass. Evaluated, confidence below the band${pct ? `, ${pct}` : ''}`
      : `No call: ${UNAVAILABLE_TEXT[signal.reason ?? 'no_line']}`

  return (
    <button
      type="button"
      onClick={onToggle}
      aria-expanded={expanded}
      aria-controls={controls}
      aria-label={spoken}
      data-direction={signal.direction}
      className={cn(
        'inline-flex min-h-[38px] w-full items-center justify-between gap-2 rounded-md border px-3 text-left transition-colors sm:w-auto sm:min-w-[210px]',
        tone,
      )}
    >
      <span className="flex min-w-0 items-baseline gap-1.5">
        <span className="text-[11px] font-extrabold uppercase tracking-wider">
          {signal.direction === 'over' ? 'Over' : signal.direction === 'under' ? 'Under' : signal.direction === 'pass' ? 'Pass' : 'No call'}
        </span>
        {signal.threshold !== null && (signal.direction === 'over' || signal.direction === 'under') && (
          <span className="font-numeric text-sm font-bold">{signal.threshold.toFixed(1)}</span>
        )}
        {(signal.direction === 'over' || signal.direction === 'under') && (
          <span className="text-[10px] uppercase tracking-wider opacity-80">{label}</span>
        )}
        {signal.direction === 'unavailable' && (
          <span className="truncate text-[11px] text-[var(--text-tertiary)]">
            · {UNAVAILABLE_TEXT[signal.reason ?? 'no_line']}
          </span>
        )}
        {signal.direction === 'pass' && (
          <span className="text-[11px] text-[var(--text-tertiary)]">· below the band</span>
        )}
      </span>
      <span className="flex shrink-0 items-center gap-1.5">
        {pct && signal.direction !== 'unavailable' && (
          <span className="font-numeric text-sm font-bold">{pct}</span>
        )}
        <span aria-hidden="true" className="text-[var(--text-tertiary)]">{expanded ? '▴' : '▾'}</span>
      </span>
    </button>
  )
}
