import { pct } from '@/lib/format'
import type { GameBoxScore } from '@/lib/espn'

/**
 * Team totals, side by side, from the SUMMARY endpoint.
 *
 * **This replaced a table that had one row in it.** The warehouse's team
 * columns were parsed with the summary endpoint's stat names while the
 * warehouse is built from the scoreboard, which spells them differently —
 * exactly one column matched, `assists`, so every archived game rendered a
 * "team box score" consisting of the assist count. The loader is fixed for
 * future ingests, but the complete set was already arriving here with the
 * player lines, so this reads it from there and needs no re-ingest at all.
 *
 * The percentage rows are derived from made and attempted rather than read
 * from the feed's own `FG%`, so a shooting line and its percentage can never
 * disagree on the same row.
 */
export function TeamTotals({ box }: { box: GameBoxScore }) {
  if (box.teams.length < 2) return null
  const [first, second] = box.teams
  const labels = first.labels.filter(
    (label) => label !== 'MIN' && label !== '+/-',
  )
  if (!labels.length) return null

  const shooting: Array<[string, string]> = [
    ['FG', 'Field goals'],
    ['3PT', 'Three-pointers'],
    ['FT', 'Free throws'],
  ]

  return (
    <section className="mb-6">
      <h2 className="mb-3 text-sm">Team totals</h2>
      <div className="card overflow-x-auto" tabIndex={0} role="region" aria-label="Game team totals">
        <table>
          <thead>
            <tr>
              <th scope="col">Stat</th>
              <th scope="col" className="numeric text-right">
                {first.abbreviation ?? first.displayName}
              </th>
              <th scope="col" className="numeric text-right">
                {second.abbreviation ?? second.displayName}
              </th>
            </tr>
          </thead>
          <tbody>
            {labels.map((label) => {
              const a = first.totals[label]
              const b = second.totals[label]
              if (a === undefined && b === undefined) return null
              const shot = shooting.find(([key]) => key === label)
              return (
                <tr key={label}>
                  <td className="text-[var(--text-secondary)]">
                    {shot ? shot[1] : label}
                  </td>
                  <td className="numeric text-right">
                    {a ?? '—'}
                    {shot ? <Percent value={a} /> : null}
                  </td>
                  <td className="numeric text-right">
                    {b ?? '—'}
                    {shot ? <Percent value={b} /> : null}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** The percentage behind a "36-92" shooting line, derived not read. */
function Percent({ value }: { value?: string }) {
  if (!value || !value.includes('-')) return null
  const [made, attempted] = value.split('-').map(Number)
  if (!Number.isFinite(made) || !Number.isFinite(attempted) || attempted <= 0) {
    return null
  }
  return (
    <span className="ml-1.5 text-[10px] text-[var(--text-tertiary)]">
      {pct(made / attempted, 1)}
    </span>
  )
}
