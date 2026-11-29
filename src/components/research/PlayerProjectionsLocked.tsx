/*
 * What stands in for the player panel when this request may not see it.
 *
 * It carries no estimate, no count and no artifact detail: the page never loaded the forecast for
 * an unauthorised request, so there is nothing here but the invitation to authenticate. The link
 * goes back through the server, which is what asks for credentials -- and it is only offered when
 * there is a password to give. Where none is configured the feature is simply not published, and
 * offering a sign-in that cannot succeed would be a lie.
 */
export function PlayerProjectionsLocked({ reason, canSignIn }: { reason: string | null; canSignIn: boolean }) {
  return (
    <section className="card p-6" data-testid="players-locked">
      <p className="eyebrow">Player projections</p>
      <h2 className="mt-2 text-lg text-[var(--text-primary)]">Research access required</h2>
      <p className="mt-2 max-w-prose text-sm text-[var(--text-secondary)]">
        {reason
          ? `Player projections are unavailable: ${reason}`
          : canSignIn
            ? 'Per-player projections are experimental research and are not published. Sign in to view them.'
            : 'Per-player projections are experimental research and are not published.'}
      </p>
      {reason || !canSignIn ? null : (
        <a
          href="?tab=players"
          className="mt-4 inline-flex min-h-[40px] items-center rounded-full border border-[var(--border-color)] px-5 text-xs font-semibold hover:border-[var(--border-hover)]"
          data-testid="players-signin"
        >
          Sign in
        </a>
      )}
    </section>
  )
}
