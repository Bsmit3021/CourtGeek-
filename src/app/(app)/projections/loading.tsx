/*
 * The projections page is rendered per request now, because what it may contain depends on the
 * request's own credentials, so it gets a skeleton. Shaped like the tab bar and a panel; it says
 * nothing about what the panel will hold, because that is not settled until the server decides.
 */
export default function ProjectionsLoading() {
  return (
    <div aria-busy="true" aria-label="Loading projections">
      <p role="status" className="mb-3 text-xs text-[var(--text-secondary)]">Loading projections…</p>
      <div className="skeleton-shimmer h-8 w-48 rounded-sm" />
      <div className="skeleton-shimmer mt-5 h-11 w-72 rounded-full" />
      <div className="card mt-5 p-4">
        {[0, 1, 2, 3, 4, 5].map((k) => <div key={k} className="skeleton-shimmer mt-2 h-9 w-full rounded-sm" />)}
      </div>
    </div>
  )
}
