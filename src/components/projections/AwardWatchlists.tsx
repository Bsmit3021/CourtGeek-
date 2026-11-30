/**
 * Award sections without a verified source. CourtGeek has no award model and
 * no published contender list for these awards, so each section says so
 * rather than ranking players by a rule nobody validated. When a sourced list
 * is added it renders through the same card as the MVP watchlist.
 */
export const AWARDS = [
  { id: 'roy', name: 'Rookie of the Year', needs: 'a verified rookie list (draft class and experience) and a dated expert ranking' },
  { id: 'dpoy', name: 'Defensive Player of the Year', needs: 'a dated expert ranking; published box scores do not measure defence' },
  { id: 'mip', name: 'Most Improved Player', needs: 'a dated expert ranking; a raw year-over-year change is not a contender list' },
  { id: 'smoy', name: 'Sixth Man of the Year', needs: 'a dated expert ranking of eligible reserves' },
  { id: 'clutch', name: 'Clutch Player of the Year', needs: 'a dated expert ranking; clutch-time splits are not published here' },
] as const

export function AwardWatchlists() {
  return (
    <section aria-labelledby="awards-title" className="mb-8">
      <h2 id="awards-title" className="mb-3 text-sm">Other awards</h2>
      <ul className="card divide-y divide-[var(--border-color)]">
        {AWARDS.map((award) => (
          <li key={award.id} id={`award-${award.id}`} data-award={award.id} className="px-3 pt-3">
            <h3 className="text-sm">{award.name}</h3>
            <p role="status" className="mt-0.5 text-xs text-[var(--text-secondary)]">No verified contender list published.</p>
            <details className="text-[11px] text-[var(--text-tertiary)]">
              <summary className="min-h-[44px] cursor-pointer py-3">What it needs</summary>
              <p className="pb-3 leading-relaxed">Needs {award.needs}. No odds or probabilities are shown.</p>
            </details>
          </li>
        ))}
      </ul>
    </section>
  )
}
