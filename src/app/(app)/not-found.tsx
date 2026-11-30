import Link from 'next/link'

/**
 * In-shell 404 — an unknown game id or team abbreviation lands here with the
 * navigation intact, rather than on a bare default page.
 */
export default function NotFound() {
  return (
    <div className="card mx-auto mt-12 max-w-md p-6 text-center">
      <p className="eyebrow">Not found</p>
      <h1 className="mt-1 text-lg">Page not found</h1>
      <p className="mt-2 text-sm text-[var(--text-secondary)]">
        Nothing lives at this address. The schedule holds the games this site
        has published.
      </p>
      <div className="mt-5 flex items-center justify-center gap-4">
        <Link prefetch={false}
          href="/games"
          className="inline-flex min-h-[44px] items-center text-xs text-[var(--accent-info)] underline underline-offset-4"
        >
          Schedule
        </Link>
      </div>
    </div>
  )
}
