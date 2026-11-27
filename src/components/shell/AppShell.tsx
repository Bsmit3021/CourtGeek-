'use client'

import { AnimatePresence, motion, useIsPresent, useReducedMotion } from 'framer-motion'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useCallback, useEffect, useRef, useState } from 'react'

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
 * **The mobile bar is four destinations plus More.** The sheet behind More
 * lists the rest, so every page stays one or two taps away on a phone.
 *
 * **Six destinations, and the research pages are not among them.** This is a
 * consumer product: someone arrives wanting one player's points line, not a
 * season simulation. `/season`, `/projections`, `/predict` and
 * `/beta-forecast` keep their routes, their data and their tests — they are
 * simply not what the chrome offers first. Nothing was deleted; a reader who
 * has one bookmarked still lands on it.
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
  '/saved': 'M6.5 3.5h11v17l-5.5-4-5.5 4z',
  '/about': 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM12 11v5.5M12 7.6v.9',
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
  { href: '/saved', label: 'Saved', short: 'Saved' },
  { href: '/about', label: 'About', short: 'About' },
]

// Forecast takes a bar slot rather than hiding in the sheet: it is a primary
// destination (owner instruction), and Standings is the one of the six a
// reader reaches for least often on a phone.
const MOBILE_BAR = ['/', '/games', '/players', '/forecast']
const MOBILE_NAV = NAV.filter((item) => MOBILE_BAR.includes(item.href))
const MOBILE_MORE = NAV.filter((item) => !MOBILE_BAR.includes(item.href))

function isActive(pathname: string, href: string): boolean {
  if (href === '/') return pathname === '/'
  return pathname === href || pathname.startsWith(`${href}/`)
}

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || '/'
  const reduced = useReducedMotion()
  const [moreState, setMoreState] = useState({ id: 0, open: false })
  const moreOpen = moreState.open
  const moreTriggerRef = useRef<HTMLButtonElement>(null)
  const openMore = useCallback(() => {
    setMoreState(state => ({ id: state.id + 1, open: true }))
  }, [])
  const closeMore = useCallback(() => {
    setMoreState(state => state.open ? { ...state, open: false } : state)
  }, [])
  const dismissMore = useCallback(() => {
    closeMore()
    moreTriggerRef.current?.focus({ preventScroll: true })
  }, [closeMore])

  // Feed the in-app history stack that <BackLink> reads.
  useEffect(() => {
    recordVisit(pathname)
  }, [pathname])

  // Navigating closes the sheet — the tap already answered it.
  useEffect(closeMore, [pathname, closeMore])

  const moreActive = MOBILE_MORE.some((item) => isActive(pathname, item.href))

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
            <p className="text-[10px] leading-relaxed text-[var(--text-tertiary)]">
              Forecasts are compared with historical markets. Nothing here is
              betting advice.{' '}
              <Link
                href="/about"
                className="text-[var(--accent-info)] hover:underline"
              >
                How it works
              </Link>
            </p>
          </div>
        </footer>
      </div>

      {/* Mobile "More" sheet. Sits above the tab bar; closes on navigation,
          Escape, or a tap on the overlay. */}
      {/* Reopening gets a fresh presence boundary; old exit completion must
          not remove the new sheet or change its focus. */}
      <AnimatePresence key={moreState.id}>
        {moreOpen ? (
          <MoreSheet
            pathname={pathname}
            reduced={!!reduced}
            onDismiss={dismissMore}
            onNavigate={closeMore}
          />
        ) : null}
      </AnimatePresence>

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
        <button
          ref={moreTriggerRef}
          type="button"
          onClick={() => moreOpen ? dismissMore() : openMore()}
          aria-expanded={moreOpen}
          aria-controls="mobile-more-sheet"
          className={cn(
            'relative isolate flex min-h-[52px] items-center justify-center rounded-full px-1 text-center text-[11px]',
            moreActive
              ? 'font-medium text-[var(--selected-text)]'
              : moreOpen
              ? 'font-medium text-[var(--text-primary)]'
              : 'text-[var(--text-tertiary)]',
          )}
        >
          {moreActive ? <TabIndicator reduced={!!reduced} /> : null}
          More
        </button>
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

/**
 * Everything the four-slot bar cannot carry, as a bottom sheet. A grid of
 * plain labelled targets — no icons to learn, same order as the sidebar.
 */
function MoreSheet({
  pathname,
  reduced,
  onDismiss,
  onNavigate,
}: {
  pathname: string
  reduced: boolean
  onDismiss: () => void
  onNavigate: () => void
}) {
  const panelRef = useRef<HTMLDivElement>(null)
  const isPresent = useIsPresent()

  useEffect(() => {
    if (!isPresent) return
    panelRef.current?.focus({ preventScroll: true })

    // `aria-modal` tells assistive tech the rest of the page is inert; Tab has
    // to agree with it, or focus walks into the tab bar behind the overlay.
    function focusables(): HTMLElement[] {
      const panel = panelRef.current
      if (!panel) return []
      return Array.from(
        panel.querySelectorAll<HTMLElement>(
          'a[href], button:not([disabled]), [tabindex]:not([tabindex="-1"])',
        ),
      ).filter(
        (el) =>
          !el.hasAttribute('disabled') &&
          el.getAttribute('aria-hidden') !== 'true' &&
          !el.closest('[hidden]'),
      )
    }

    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault()
        onDismiss()
        return
      }
      if (event.key !== 'Tab') return
      const panel = panelRef.current
      if (!panel) return
      const items = focusables()
      // Nothing to land on: hold focus on the panel itself rather than letting
      // Tab fall through to the page behind.
      if (items.length === 0) {
        event.preventDefault()
        panel.focus({ preventScroll: true })
        return
      }
      const first = items[0]
      const last = items[items.length - 1]
      const active = document.activeElement as HTMLElement | null
      const inside = !!active && panel.contains(active)
      if (!inside) {
        event.preventDefault()
        ;(event.shiftKey ? last : first).focus()
        return
      }
      if (event.shiftKey && (active === first || active === panel)) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && active === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [isPresent, onDismiss])

  return (
    <div
      className="fixed inset-0 z-40 md:hidden"
      role="presentation"
      aria-hidden={!isPresent || undefined}
      style={!isPresent ? { pointerEvents: 'none' } : undefined}
    >
      <motion.button
        type="button"
        aria-label="Close menu"
        onClick={onDismiss}
        disabled={!isPresent}
        className="absolute inset-0 h-full w-full cursor-default bg-[var(--overlay-bg)]"
        initial={reduced ? false : { opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={reduced ? undefined : { opacity: 0 }}
        transition={{ duration: 0.18 }}
      />
      <motion.div
        id={isPresent ? 'mobile-more-sheet' : undefined}
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-label="More pages"
        tabIndex={-1}
        className="absolute bottom-[calc(80px+env(safe-area-inset-bottom,0px))] left-3 right-3 rounded-[var(--radius-panel)] border border-[var(--border-color)] bg-[var(--sheet-bg)] p-3 shadow-[var(--shadow-lg)] outline-none"
        initial={reduced ? false : { y: 24, opacity: 0 }}
        animate={{ y: 0, opacity: 1 }}
        exit={reduced ? undefined : { y: 24, opacity: 0 }}
        transition={{ duration: 0.24, ease: EASE_OUT }}
      >
        <nav aria-label="More pages" className="grid grid-cols-2 gap-1">
          {MOBILE_MORE.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              onClick={onNavigate}
              tabIndex={isPresent ? undefined : -1}
              aria-current={isActive(pathname, item.href) ? 'page' : undefined}
              className={cn(
                'flex min-h-[44px] items-center rounded-full px-4 text-sm transition-colors',
                isActive(pathname, item.href)
                  ? 'bg-[var(--selected-bg)] font-medium text-[var(--selected-text)]'
                  : 'text-[var(--text-tertiary)] hover:text-[var(--text-secondary)]',
              )}
            >
              {item.label}
            </Link>
          ))}
        </nav>
      </motion.div>
    </div>
  )
}
