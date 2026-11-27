import Link from 'next/link'

/**
 * The compact "Next Game Forecast" band on a player profile.
 *
 * It reserves the three markets and says, for each, what is actually
 * published. No projection exists today: the only published player model is
 * research-only with an inconclusive evaluation, and it lives behind the
 * Forecast Lab's password gate. So the band shows an em dash per market and
 * one sentence explaining it, rather than a number nobody validated.
 *
 * It is deliberately thin. The full evidence — the posted line, the last ten
 * games and how many cleared it — is on /forecast, and duplicating it here
 * would be a second place to keep correct.
 */
export function NextGameForecast({ athleteId }: { athleteId?: string | null }) {
  return (
    <section aria-labelledby="profile-next-forecast" className="card mb-8 p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <p className="eyebrow">Next game</p>
          <h2 id="profile-next-forecast" className="mt-1 text-sm">Forecast</h2>
        </div>
        <Link href="/forecast" prefetch={false}
          className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
          Open the forecast board →
        </Link>
      </div>

      <dl className="mt-3 grid grid-cols-3 gap-3">
        {(['PTS', 'REB', 'AST'] as const).map((label) => (
          <div key={label}>
            <dt className="text-[10px] uppercase tracking-wider text-[var(--text-tertiary)]">{label}</dt>
            <dd className="mt-0.5 font-numeric text-lg font-bold text-[var(--text-secondary)]">—</dd>
            <dd className="text-[10px] text-[var(--text-tertiary)]">not published</dd>
          </div>
        ))}
      </dl>

      <p className="mt-3 text-xs leading-relaxed text-[var(--text-tertiary)]">
        No projection is published for this player. The player model is marked
        research-only and its last evaluation was inconclusive, so it claims no
        calibrated probability. Posted lines and completed-game history are on
        the forecast board.
      </p>
      {athleteId && (
        <p className="mt-1 font-numeric text-[10px] text-[var(--text-tertiary)]">ESPN {athleteId}</p>
      )}
    </section>
  )
}
