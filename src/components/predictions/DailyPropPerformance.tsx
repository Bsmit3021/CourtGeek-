import { previousEasternDay, type PropPerformance } from '@/lib/dailyPropPerformance'

const stats = [['pts', 'PTS'], ['reb', 'REB'], ['ast', 'AST']] as const

export function DailyPropPerformance({ performance, now }: { performance: PropPerformance; now: number | null }) {
  const day = now === null ? performance.day : previousEasternDay(now)
  const current = day === performance.day
  const date = new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }).format(new Date(day + 'T00:00:00Z'))
  return (
    <section aria-label="Previous day prop prediction hit rates" data-testid="daily-prop-performance" className="w-full shrink-0 sm:w-auto"
      title="Observed directional agreement on matched final results using the median archived pregame line per player and stat. Pushes, missing results and tied predictions are excluded.">
      <p className="mb-1 text-[10px] uppercase tracking-wide text-[var(--text-tertiary)] sm:text-right">Previous day · {date}</p>
      <div className="grid grid-cols-3 gap-2">
        {stats.map(([key, label]) => {
          const count = current ? performance.stats[key] : { correct: 0, incorrect: 0 }
          const total = count.correct + count.incorrect
          return <div key={key} className="card min-w-0 px-2.5 py-2 text-center sm:min-w-[5.25rem]">
            <p className="font-numeric text-[10px] text-[var(--text-secondary)]">{label}</p>
            <p data-testid={'daily-hit-' + key} className="font-numeric text-xl font-semibold text-[var(--accent-brand)]">{total ? (100 * count.correct / total).toFixed(1) + '%' : '—'}</p>
            <p className="font-numeric whitespace-nowrap text-[10px] text-[var(--text-tertiary)]">{total ? count.correct + ' / ' + total + ' correct' : 'No graded data'}</p>
          </div>
        })}
      </div>
      <p className="mt-1 text-[10px] text-[var(--text-tertiary)] sm:text-right">Matched final results · directional hit rate</p>
    </section>
  )
}
