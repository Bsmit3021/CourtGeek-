'use client'

import { useCallback, useEffect, useRef, useState } from 'react'

import { IntentLink } from '@/components/shell/IntentLink'
import { isActive, NAV_SECTIONS, NavIcon } from '@/components/shell/navigation'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { cn } from '@/lib/utils'

export const SIDEBAR_STORAGE_KEY = 'courtgeek.sidebar'
/** Matches the `min-width: 1024px` rules for `.app-shell` in globals.css. */
const WIDE_QUERY = '(min-width: 1024px)'

/**
 * The sidebar has two behaviours, by width:
 *
 * - **1024px and up:** expanded by default. Collapsing it to an icon rail
 *   moves the page over and is remembered on this device.
 * - **768-1023px (tablets, split screen):** a rail by default. Expanding it
 *   lays the full sidebar over the page, which keeps its width, and it closes
 *   on navigation, Escape, an outside click or focus leaving it.
 */
export function useSidebar(pathname: string) {
  const wide = useMediaQuery(WIDE_QUERY, true)
  const [collapsed, setCollapsed] = useState(false)
  const [overlay, setOverlay] = useState(false)

  useEffect(() => {
    try {
      setCollapsed(window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === 'collapsed')
    } catch {
      // Storage unavailable: the sidebar simply starts expanded.
    }
  }, [])

  const close = useCallback(() => setOverlay(false), [])
  useEffect(close, [pathname, wide, close])

  const toggle = () => {
    if (!wide) {
      setOverlay((open) => !open)
      return
    }
    const next = !collapsed
    setCollapsed(next)
    try {
      window.localStorage.setItem(SIDEBAR_STORAGE_KEY, next ? 'collapsed' : 'expanded')
    } catch {
      // The choice still applies for this visit.
    }
  }

  return {
    collapsed,
    overlay: overlay && !wide,
    expanded: wide ? !collapsed : overlay,
    toggle,
    close,
  }
}

export function Sidebar({ pathname, sidebar }: { pathname: string; sidebar: ReturnType<typeof useSidebar> }) {
  const { overlay, expanded, toggle, close } = sidebar
  const toggleRef = useRef<HTMLButtonElement>(null)
  const toggleLabel = expanded ? 'Collapse sidebar' : 'Expand sidebar'

  useEffect(() => {
    if (!overlay) return
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      event.preventDefault()
      close()
      toggleRef.current?.focus({ preventScroll: true })
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [overlay, close])

  return (
    <>
      {overlay ? (
        // A pointer affordance only; keyboard readers have Escape and the toggle.
        <div aria-hidden="true" data-testid="sidebar-backdrop" onClick={close}
          className="fixed inset-0 z-20 hidden bg-[var(--overlay-bg)] md:block" />
      ) : null}
      {/* `aria-label` belongs on the <nav> inside, not on this <aside>. */}
      <aside
        className="shell-sidebar fixed left-0 top-0 z-30 hidden h-full flex-col overflow-hidden border-r border-[var(--nav-border)] bg-[var(--nav-bg)] md:flex"
        onBlur={(event) => {
          // An overlay must not sit on top of whatever took focus next.
          const next = event.relatedTarget
          if (overlay && next && !event.currentTarget.contains(next)) close()
        }}
      >
        <IntentLink href="/" aria-label="CourtGeek home" onClick={close}
          className="mx-2 mt-2 flex min-h-[44px] shrink-0 items-center gap-2.5 rounded-md px-[13px]">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/favicon.svg" alt="" width={22} height={22} aria-hidden="true" className="shrink-0" />
          <span className="shell-text whitespace-nowrap text-[15px] font-semibold tracking-[-0.01em] text-[var(--accent-brand)]">
            CourtGeek
          </span>
        </IntentLink>

        <nav id="primary-sidebar" aria-label="Primary" className="flex min-h-0 flex-1 flex-col overflow-y-auto px-2 py-2">
          {NAV_SECTIONS.map((section) => (
            <div key={section.id} className={cn('shell-section', section.end && 'shell-section-end')}>
              {section.label ? (
                <p id={`nav-${section.id}`}
                  className="shell-text whitespace-nowrap px-2.5 pb-1 pt-2 text-[10px] font-semibold uppercase tracking-[0.1em] text-[var(--text-tertiary)]">
                  {section.label}
                </p>
              ) : null}
              <ul aria-labelledby={section.label ? `nav-${section.id}` : undefined} className="grid gap-0.5">
                {section.items.map((item) => {
                  const active = isActive(pathname, item)
                  return (
                    <li key={item.href}>
                      <IntentLink
                        href={item.href}
                        title={item.label}
                        onClick={close}
                        aria-current={active ? 'page' : undefined}
                        className={cn(
                          'relative flex min-h-[40px] items-center gap-2.5 rounded-md px-[14px] text-[13px] transition-colors focus-visible:-outline-offset-2',
                          active
                            ? 'bg-[var(--selected-bg)] font-semibold text-[var(--selected-text)]'
                            : 'text-[var(--text-secondary)] hover:bg-[var(--card-hover)] hover:text-[var(--text-primary)]',
                        )}
                      >
                        {/* The bar marks the current page by shape, not colour alone. */}
                        {active ? <span aria-hidden="true" className="absolute inset-y-2 left-0 w-[3px] rounded-r-full bg-[var(--accent-brand)]" /> : null}
                        <NavIcon path={item.icon} />
                        <span className="shell-text whitespace-nowrap">{item.label}</span>
                      </IntentLink>
                    </li>
                  )
                })}
              </ul>
            </div>
          ))}
        </nav>

        <button ref={toggleRef} type="button" onClick={toggle}
          aria-expanded={expanded} aria-controls="primary-sidebar" title={toggleLabel}
          className="mx-2 mb-2 flex min-h-[44px] shrink-0 items-center gap-2.5 rounded-md px-[14px] text-[13px] text-[var(--text-secondary)] transition-colors hover:bg-[var(--card-hover)] hover:text-[var(--text-primary)] focus-visible:-outline-offset-2">
          <NavIcon path={expanded ? 'M13 7l-5 5 5 5M18 7l-5 5 5 5' : 'M11 7l5 5-5 5M6 7l5 5-5 5'} />
          <span className="shell-text whitespace-nowrap">{toggleLabel}</span>
        </button>
      </aside>
    </>
  )
}
