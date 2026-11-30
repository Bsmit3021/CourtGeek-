/**
 * Read the standings again, now. It stays in place while the request runs, so
 * keyboard focus is not dropped between the press and the answer.
 */
export function StandingsRetry({ standings, show }: { standings: { loading: boolean; retry: () => void }; show: boolean }) {
  if (!show) return null
  return (
    <button type="button" aria-disabled={standings.loading || undefined}
      onClick={() => { if (!standings.loading) standings.retry() }}
      className="mt-1 inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4">
      {standings.loading ? 'Trying again…' : 'Try again'}
    </button>
  )
}
