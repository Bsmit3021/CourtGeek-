'use client'

import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { useEffect } from 'react'

import { PageTransition } from '@/components/motion/PageTransition'
import { MobileNav } from '@/components/shell/MobileNav'
import { Sidebar, useSidebar } from '@/components/shell/Sidebar'
import { recordVisit } from '@/lib/navstack'

/**
 * The app chrome: a labelled, collapsible sidebar from `md` up, and a top bar
 * with a bottom tab bar on phones. Destinations live in `./navigation`.
 *
 * **There is no search in the chrome.** Player and team search stays on the
 * pages that already load its index (Today and Players); putting it here would
 * ship that index with every page.
 *
 * `/predict` keeps its route and stays out of the menus; game pages link to
 * it. `/beta-forecast` redirects to `/forecast` in `src/middleware.ts`.
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || '/'
  const sidebar = useSidebar(pathname)
  // Feed the in-app history stack that <BackLink> reads.
  useEffect(() => {
    recordVisit(pathname)
  }, [pathname])

  return (
    <div className="app-shell min-h-screen"
      data-sidebar={sidebar.collapsed ? 'collapsed' : 'expanded'}
      data-overlay={sidebar.overlay ? 'open' : undefined}>
      <Sidebar pathname={pathname} sidebar={sidebar} />

      {/* Mobile top bar */}
      <header className="sticky top-0 z-30 flex h-[var(--shell-topbar-h)] items-center border-b border-[var(--nav-border)] bg-[var(--nav-bg)] px-4 md:hidden">
        {/* Full topbar height so the tap target clears 44px on a phone. */}
        <Link href="/" className="flex h-full items-center gap-2.5">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/favicon.svg" alt="" width={20} height={20} aria-hidden="true" />
          <span className="text-base font-semibold tracking-[-0.01em] text-[var(--accent-brand)]">
            CourtGeek
          </span>
        </Link>
      </header>

      <div className="shell-content min-w-0">
        <main id="main" tabIndex={-1} className="px-4 pb-8 pt-4 outline-none md:px-6">
          <div className="mx-auto w-full max-w-shell">
            <PageTransition>{children}</PageTransition>
          </div>
        </main>

        {/* The footer rides the content column so every reader sees it. Its
            bottom padding clears the phone tab bar. */}
        <footer className="px-4 pb-[calc(88px+env(safe-area-inset-bottom,0px))] md:px-6 md:pb-8">
          <div className="mx-auto w-full max-w-shell border-t border-[var(--border-color)] pt-4">
            <p className="text-[10px] leading-relaxed text-[var(--text-tertiary)]">
              Forecasts are compared with historical markets. Nothing here is
              betting advice.
            </p>
          </div>
        </footer>
      </div>

      <MobileNav pathname={pathname} />
    </div>
  )
}
