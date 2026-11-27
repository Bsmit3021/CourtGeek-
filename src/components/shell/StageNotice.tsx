import Link from 'next/link'

/**
 * A destination that exists in the chrome before its contents do.
 *
 * The six-item consumer sidebar landed in Stage 1, ahead of three of the
 * pages behind it. A link that 404s is worse than a link that says what is
 * coming, so each of those routes renders this instead: what the page will
 * hold, which stage builds it, and where the same information lives today.
 *
 * It states a plan, never a number. Nothing here is a forecast, a record or
 * a line, so there is nothing to mistake for data. Delete the route's use of
 * this component when the real page replaces it.
 */
export function StageNotice({
  title,
  summary,
  stage,
  links = [],
}: {
  title: string
  summary: string
  stage: string
  links?: { href: string; label: string }[]
}) {
  return (
    <div className="card max-w-2xl p-6">
      <p className="eyebrow">{stage} · not built yet</p>
      <h1 className="mt-2 text-2xl">{title}</h1>
      <p className="mt-3 text-sm leading-relaxed text-[var(--text-secondary)]">{summary}</p>
      <p className="mt-3 text-sm leading-relaxed text-[var(--text-tertiary)]">
        This page is in the navigation so the six destinations are real while the
        redesign is built. It shows no projection, record or sportsbook line until
        the page behind it is finished.
      </p>
      {links.length > 0 && (
        <nav aria-label={`Where ${title} information lives today`} className="mt-5 flex flex-wrap gap-x-5 gap-y-2">
          {links.map((link) => (
            <Link
              key={link.href}
              href={link.href}
              className="inline-flex min-h-[44px] items-center text-sm text-[var(--accent-info)] underline underline-offset-4"
            >
              {link.label} →
            </Link>
          ))}
        </nav>
      )}
    </div>
  )
}
