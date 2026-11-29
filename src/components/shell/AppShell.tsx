'use client'

import { motion, useReducedMotion } from 'framer-motion'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useEffect } from 'react'

import { PageTransition } from '@/components/motion/PageTransition'
import { EASE_OUT } from '@/lib/motion'
import { recordVisit } from '@/lib/navstack'
import { cn } from '@/lib/utils'

/**
 * The app chrome: a fixed sidebar on desktop, a bottom tab bar on mobile.
 *
 * **There is no global search.** Every destination is one tap from here, and
 * a search field printed in the chrome advertises a product bigger than this
 * one. The sibling soccer project removed its command palette for exactly
 * this reason.
 *
 * **The mobile bar holds every destination**, five of them, one tap each.
 *
 * **Five destinations, and the research pages are not among them.** This is a
 * consumer product: someone arrives wanting one player's points line, not a
 * season simulation. `/season`, `/projections` and `/predict` keep their
 * routes, their data and their tests — they are simply not what the chrome
 * offers first. Nothing was deleted; a reader who has one bookmarked still
 * lands on it, and `/beta-forecast` redirects to `/forecast`, which the bar
 * does offer, because the player-stat estimates are published there now.
 */

/*
 * Rail icons. Hand-written 24px stroke paths rather than an icon package:
 * six glyphs do not justify a dependency, and these inherit `currentColor`
 * so the active and hover states need no second asset.
 *
 * An icon alone is not a label. Every rail link carries its text in a
 * visually-hidden span and in `title`, so the accessible name is the word,
 * not a guess at the picture — and the mobile bar still shows words.
 */
const ICONS: Record<string, string> = {
  '/': 'M3 10.5 12 3l9 7.5M5.5 9.5V20h13V9.5',
  '/games': 'M4 6.5h16v13H4zM4 10.5h16M8.5 3.5v4M15.5 3.5v4',
  '/forecast': 'M3.5 16.5 9 10l4 3.5 7-8M20.5 5.5h-4.2M20.5 5.5v4.2',
  '/players': 'M8.5 11a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.4ZM2.8 20c0-3.2 2.6-5.3 5.7-5.3s5.7 2.1 5.7 5.3M16 11.2a2.6 2.6 0 1 0 0-5.2M17.4 14.9c2.2.4 3.8 2.2 3.8 4.6',
  '/standings': 'M4 20V10.5M10 20V4.5M16 20v-7M21 20H3',
}

function NavIcon({ href }: { href: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false"
      className="h-[19px] w-[19px]">
      <path d={ICONS[href]} />
    </svg>
  )
}

const NAV = [
  { href: '/', label: 'Today', short: 'Today' },
  { href: '/games', label: 'Games', short: 'Games' },
  { href: '/players', label: 'Players', short: 'Players' },
  { href: '/forecast', label: 'Forecast', short: 'Cast' },
  { href: '/standings', label: 'Standings', short: 'Stand.' },
]

// All five destinations are tabs. The bar used to hold four and hide the rest
// behind a More sheet; with Saved and How it works gone there is no rest, so
// the sheet and its button went with them rather than shipping unreachable.
// A sixth destination would need the sheet back — `git log` has it.
const MOBILE_BAR = ['/', '/games', '/players', '/forecast', '/standings']
const MOBILE_NAV = NAV.filter((item) => MOBILE_BAR.includes(item.href))

function isActive(pathname: string, href: string): boolean {
  if (href === '/') return pathname === '/'
  return pathname === href || pathname.startsWith(`${href}/`)
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || '/'
  const reduced = useReducedMotion()
  // Feed the in-app history stack that <BackLink> reads.
  useEffect(() => {
    recordVisit(pathname)
  }, [pathname])

  return (
    <div className="min-h-screen">
      {/* Desktop sidebar */}
      {/* The desktop rail: icon-width, so the dashboard keeps the page.
          `aria-label` belongs on the <nav> inside, not on this <aside> —
          a complementary landmark called "Primary" named the wrong thing. */}
      <aside className="fixed left-0 top-0 z-30 hidden h-full w-[var(--shell-sidebar-w)] flex-col items-center gap-7 border-r border-[var(--nav-border)] bg-[var(--nav-bg)] px-[11px] py-[18px] md:flex">
        <Link href="/" aria-label="CourtGeek home"
          className="grid h-[42px] w-[42px] shrink-0 place-items-center rounded-full border-2 border-[var(--border-hover)]">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/favicon.svg" alt="" width={22} height={22} aria-hidden="true" />
        </Link>
        <nav aria-label="Primary" className="flex w-full flex-1 flex-col gap-[9px] overflow-y-auto">
          {NAV.map((item) => {
            const active = isActive(pathname, item.href)
            return (
              <Link
                key={item.href}
                href={item.href}
                title={item.label}
                aria-current={active ? 'page' : undefined}
                className={cn(
                  'grid min-h-[47px] place-items-center rounded-lg transition-colors',
                  active
                    ? 'bg-[var(--rail-active-bg)] text-[var(--rail-active-ink)]'
                    : 'text-[var(--text-tertiary)] hover:bg-[var(--card-hover)] hover:text-[var(--text-primary)]',
                )}
              >
                <NavIcon href={item.href} />
                <span className="sr-only">{item.label}</span>
              </Link>
            )
          })}
        </nav>
      </aside>

      {/* Mobile top bar */}
      <header className="sticky top-0 z-30 flex h-[var(--shell-topbar-h)] items-center border-b border-[var(--nav-border)] bg-[var(--nav-bg)] px-4 backdrop-blur-md md:hidden">
        {/* Full topbar height so the tap target clears 44px on a phone; the
            logo itself is unchanged, and the header already centres it. */}
        <Link href="/" className="flex h-full items-center gap-2.5">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/favicon.svg" alt="" width={20} height={20} aria-hidden="true" />
          <span className="text-base font-semibold tracking-[-0.01em] text-[var(--accent-brand)]">
            CourtGeek
          </span>
        </Link>
      </header>

      <div className="md:ml-[var(--shell-sidebar-w)]">
        <main id="main" className="px-4 pb-8 pt-6 md:px-8">
          <div className="mx-auto w-full max-w-shell">
            <PageTransition>{children}</PageTransition>
          </div>
        </main>

        {/* The footer rides the content column so every reader sees it —
            the previous home of this text was the desktop sidebar, which a
            phone never renders. */}
        <footer className="px-4 pb-28 md:px-8 md:pb-10">
          <div className="mx-auto w-full max-w-shell border-t border-[var(--border-color)] pt-4">
            {/* The disclaimer stands on its own. It used to end in a "How it
                works" link; that page is gone, and a sentence a reader cannot
                follow up is better than one that 404s. */}
            <p className="text-[10px] leading-relaxed text-[var(--text-tertiary)]">
              Forecasts are compared with historical markets. Nothing here is
              betting advice.
            </p>
          </div>
        </footer>
      </div>

      {/* Mobile bottom bar. 44px minimum tap target — anything smaller fails
          the responsive audit. */}
      <nav
        className="surface-light fixed bottom-[calc(10px+env(safe-area-inset-bottom,0px))] left-3 right-3 z-40 grid grid-cols-5 rounded-full border border-[var(--border-color)] bg-[var(--card-bg)] p-1 shadow-[var(--shadow-lg)] md:hidden"
        aria-label="Primary"
      >
        {MOBILE_NAV.map((item) => {
          const active = isActive(pathname, item.href)
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? 'page' : undefined}
              className={cn(
                'relative isolate flex min-h-[52px] items-center justify-center px-1 text-center text-[11px]',
                active
                  ? 'font-medium text-[var(--selected-text)]'
                  : 'text-[var(--text-tertiary)]',
              )}
            >
              {active ? <TabIndicator reduced={!!reduced} /> : null}
              {item.short}
            </Link>
          )
        })}
      </nav>
    </div>
  )
}

/**
 * The pill marking the active mobile tab. A shared `layoutId` makes it slide
 * between tabs on navigation; under reduced motion it is a plain static pill.
 */
function TabIndicator({ reduced }: { reduced: boolean }) {
  if (reduced) {
    return (
      <span
        aria-hidden="true"
        className="absolute inset-0 -z-10 rounded-full bg-[var(--selected-bg)]"
      />
    )
  }
  return (
    <motion.span
      layoutId="bottomnav-active"
      aria-hidden="true"
      transition={{ duration: 0.3, ease: EASE_OUT }}
      className="absolute inset-0 -z-10 rounded-full bg-[var(--selected-bg)]"
    />
  )
}
