import { dayLabel } from '@/lib/format'
import { cn } from '@/lib/utils'

const arrow = 'grid min-h-[52px] w-[44px] shrink-0 place-items-center rounded-md border border-[var(--border-color)] text-base text-[var(--text-primary)] hover:border-[var(--border-hover)] disabled:cursor-not-allowed disabled:text-[var(--text-tertiary)] disabled:opacity-40'

export function offsetDay(day: string, offset: number) {
  const date = new Date(`${day}T12:00:00Z`)
  date.setUTCDate(date.getUTCDate() + offset)
  return date.toISOString().slice(0, 10)
}

/**
 * One row of dates around the selected one, between arrows that jump to the
 * previous and next day with published games. Seven dates from `sm` up and
 * five on a phone, so the row never scrolls sideways. With enlarged text the
 * dates wrap onto further rows rather than overlapping.
 */
export function DateStrip({ day, today, count, previous, next, onSelect }: {
  day: string
  /** The reader's NBA day; null until mounted. */
  today: string | null
  count: (day: string) => number
  previous?: string
  next?: string
  onSelect: (day: string) => void
}) {
  const rail = Array.from({ length: 7 }, (_, index) => offsetDay(day, index - 3))
  return (
    <div className="flex items-stretch gap-1">
      <button type="button" aria-label="Previous published slate" className={arrow} disabled={!previous}
        onClick={() => previous && onSelect(previous)}><span aria-hidden="true">‹</span></button>
      <nav aria-label="Dates near selected day" className="flex min-w-0 flex-1 flex-wrap gap-1">
        {rail.map((value, index) => {
          const games = count(value)
          const date = new Date(`${value}T12:00:00Z`)
          const selected = value === day
          const top = value === today ? 'Today' : date.toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' })
          const short = games ? `${games} ${games === 1 ? 'gm' : 'gms'}` : ''
          return (
            <button key={value} type="button" aria-pressed={selected}
              aria-current={value === today ? 'date' : undefined}
              // The visible words come first, so saying them selects the date.
              aria-label={`${top} ${date.getUTCDate()}, ${short || '–'}: ${dayLabel(value)}, ${games} published ${games === 1 ? 'game' : 'games'}`}
              onClick={() => onSelect(value)}
              className={cn(
                'min-h-[52px] min-w-[2.25rem] flex-1 basis-0 flex-col items-center justify-center rounded-md border font-numeric leading-tight transition-colors',
                index === 0 || index === 6 ? 'hidden sm:flex' : 'flex',
                selected ? 'is-selected'
                  : 'border-transparent text-[var(--text-secondary)] hover:border-[var(--border-hover)]')}>
              <span className="text-[10px] uppercase">
                {top}
              </span>{' '}
              <span className="numeric text-base">{date.getUTCDate()}</span>{' '}
              <span aria-hidden="true" className="text-[9px] text-[var(--text-tertiary)]">
                {short || '–'}
              </span>
            </button>
          )
        })}
      </nav>
      <button type="button" aria-label="Next published slate" className={arrow} disabled={!next}
        onClick={() => next && onSelect(next)}><span aria-hidden="true">›</span></button>
    </div>
  )
}
