export default function ForecastLabLoading() {
  return (
    <div aria-busy="true" aria-label="Loading forecasts">
      <p role="status" className="mb-3 text-xs text-[var(--text-secondary)]">Loading forecasts…</p>
      <div className="skeleton-shimmer h-8 w-48 rounded-sm" />
      <div className="skeleton-shimmer mt-4 h-12 w-full rounded-md" />
      <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
        {[0, 1, 2, 3].map((k) => <div key={k} className="card skeleton-shimmer h-24" />)}
      </div>
      <div className="card mt-4 p-4">
        {[0, 1, 2, 3, 4, 5].map((k) => <div key={k} className="skeleton-shimmer mt-2 h-9 w-full rounded-sm" />)}
      </div>
    </div>
  )
}
