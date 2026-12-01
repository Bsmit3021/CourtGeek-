import { StatTile } from '@/components/primitives/StatTile'
import type { MeasuredBlock } from '@/lib/artifacts'
import { num, signed, stamp } from '@/lib/format'

/**
 * The evidence panel.
 *
 * **Deliberately not a tab.** Every percentage on this site is
 * unfalsifiable without it. It renders below the numbers it justifies. The
 * conclusion is always visible; the scores behind it open on request (owner,
 * 2026-11-30).
 *
 * It states the gap to the market rather than an accuracy, because an
 * accuracy with no benchmark is a number about the schedule, not about the
 * model. And it labels the basis: this is a historical walk-forward, not a
 * live published record, and the two are never merged.
 */
export function EvidencePanel({ measured, note }: {
  measured: MeasuredBlock | undefined
  /** What these checks do and do not cover on the page showing them. */
  note?: string
}) {
  if (!measured?.available) {
    return (
      <section className="card mt-8 p-5">
        <h2 className="text-sm">Evidence</h2>
        <p className="mt-2 text-xs text-[var(--text-tertiary)]">
          No benchmark has been published yet
          {measured?.reason ? ` — ${measured.reason}` : ''}. Until one is,
          treat every probability on this page as unverified.
        </p>
      </section>
    )
  }

  const boot = measured.bootstrap
  const gap = measured.gap_to_market
  const verdict = gap === undefined ? null
    : gap > 0 ? 'In past testing, the betting market was more accurate than this model.'
      : 'In past testing, this model was not behind the betting market.'

  return (
    <section className="card mt-8 px-5 pb-1 pt-4">
      <h2 className="text-sm">Evidence</h2>
      {verdict ? <p className="mt-2 text-xs leading-relaxed text-[var(--text-primary)]">{verdict}</p> : null}
      {note ? <p className="mt-1 text-[11px] leading-relaxed text-[var(--text-secondary)]">{note}</p> : null}

      <details data-evidence-detail>
      <summary className="min-h-[44px] cursor-pointer py-3 text-xs text-[var(--accent-info)]">Show scores and method</summary>
      <p className="font-numeric text-[10px] text-[var(--text-tertiary)]">Scored {stamp(measured.generated_at)}</p>
      <div className="mt-3 overflow-x-auto" role="region" aria-label="Model and market accuracy table" tabIndex={0}>
        <table>
          <thead>
            <tr>
              <th scope="col">Forecast</th>
              <th scope="col" className="numeric text-right">Error score</th>
              <th scope="col" className="numeric text-right">Behind market</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Betting market</td>
              <td className="numeric text-right">{num(measured.market_brier, 4)}</td>
              <td className="numeric text-right text-[var(--text-tertiary)]">—</td>
            </tr>
            <tr>
              <td>CourtGeek model</td>
              <td className="numeric text-right">{num(measured.model_brier, 4)}</td>
              <td className="numeric text-right">
                {signed(measured.gap_to_market, 4)}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <p className="mt-3 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
        Error score is the Brier score of win probabilities: lower is better. Basis:{' '}
        {measured.basis ?? 'historical walk-forward; not a live published record'}. Backfilled prices
        have no independently verified closing timestamp.
      </p>

        <dl className="tiles mt-3 [--gap:1rem] [--tile:8rem]">
          <StatTile dl label="Games compared">
            {measured.paired_n?.toLocaleString() ?? '—'}
          </StatTile>
          <StatTile dl label="Games tested">
            {measured.walk_forward_n?.toLocaleString() ?? '—'}
          </StatTile>
          <StatTile dl label="Error, all tested">
            {num(measured.walk_forward_brier, 4)}
          </StatTile>
          <StatTile dl label="Calibration error">
            {num(measured.walk_forward_ece, 4)}
          </StatTile>
        </dl>
        {boot ? (
          <p className="mt-3 text-[11px] leading-relaxed text-[var(--text-tertiary)]">
            Gap to market, paired bootstrap: {num(boot.mean_diff, 5)}, 95% interval {num(boot.ci_low, 5)} to{' '}
            {num(boot.ci_high, 5)}. Tests are walk-forward: each game is scored using only earlier games.
          </p>
        ) : null}
      <div className="h-3" />
      </details>
    </section>
  )
}
