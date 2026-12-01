'use client'

import { AnimatePresence, motion, useIsPresent, useReducedMotion } from 'framer-motion'
import { useCallback, useEffect, useRef, useState } from 'react'

import { IntentLink } from '@/components/shell/IntentLink'
import { isActive, MOBILE_TABS, MORE_SECTIONS, NavIcon } from '@/components/shell/navigation'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { EASE_OUT } from '@/lib/motion'
import { cn } from '@/lib/utils'

/** Below Tailwind's `md`, where the bar is the navigation. */
const PHONE_QUERY = '(max-width: 767.98px)'

const TAB =
  'relative isolate flex min-h-[56px] min-w-0 flex-auto flex-col items-center justify-center gap-1 rounded-md text-[11px] leading-none focus-visible:-outline-offset-2'
const MORE_ICON = 'M5.5 12h.01M12 12h.01M18.5 12h.01'

/**
 * The phone navigation: four tabs and More. The More menu lists the remaining
 * destinations, so every one stays within two taps.
 */
export function MobileNav({ pathname }: { pathname: string }) {
  const reduced = !!useReducedMotion()
  const phone = useMediaQuery(PHONE_QUERY, true)
  const [more, setMore] = useState({ id: 0, open: false })
  const triggerRef = useRef<HTMLButtonElement>(null)
  const open = useCallback(() => setMore((state) => ({ id: state.id + 1, open: true })), [])
  const close = useCallback(() => setMore((state) => (state.open ? { ...state, open: false } : state)), [])
  const dismiss = useCallback(() => {
    close()
    triggerRef.current?.focus({ preventScroll: true })
  }, [close])

  // Navigating answers the menu. Growing past the phone layout hides it, and a
  // hidden menu must not keep trapping focus.
  useEffect(close, [pathname, close])
  useEffect(() => { if (!phone) close() }, [phone, close])

  const moreActive = MORE_SECTIONS.some((section) => section.items.some((item) => isActive(pathname, item)))

  return (
    <>
      {/* Reopening gets a fresh presence boundary; an old exit completing must
          not remove the new menu or move its focus. */}
      <AnimatePresence key={more.id}>
        {more.open ? (
          <MoreMenu pathname={pathname} reduced={reduced} onDismiss={dismiss} onNavigate={close} />
        ) : null}
      </AnimatePresence>

      {/* 44px minimum tap target — anything smaller fails the responsive audit.
          Tabs size from their label, so "Predictions" fits a 320px phone. */}
      <nav aria-label="Primary"
        className="fixed inset-x-0 bottom-0 z-40 flex border-t border-[var(--nav-border)] bg-[var(--nav-bg)] px-1 pb-[calc(4px+env(safe-area-inset-bottom,0px))] pt-1 md:hidden">
        {MOBILE_TABS.map((item) => {
          const active = isActive(pathname, item)
          return (
            <IntentLink key={item.href} href={item.href} onClick={close}
              aria-current={active ? 'page' : undefined}
              className={cn(TAB, active ? 'font-semibold text-[var(--selected-text)]' : 'text-[var(--text-secondary)]')}>
              {active ? <TabIndicator reduced={reduced} /> : null}
              <NavIcon path={item.icon} />
              {item.label}
            </IntentLink>
          )
        })}
        <button ref={triggerRef} type="button" onClick={() => (more.open ? dismiss() : open())}
          aria-haspopup="dialog" aria-expanded={more.open}
          aria-controls={more.open ? 'mobile-more-menu' : undefined}
          aria-current={moreActive ? 'true' : undefined}
          className={cn(TAB, moreActive
            ? 'font-semibold text-[var(--selected-text)]'
            : more.open ? 'text-[var(--text-primary)]' : 'text-[var(--text-secondary)]')}>
          {moreActive ? <TabIndicator reduced={reduced} /> : null}
          <NavIcon path={MORE_ICON} />
          More
        </button>
      </nav>
    </>
  )
}

/**
 * The marker behind the active tab, with a mint edge so it reads by shape too.
 * It slides between tabs on navigation; under reduced motion it is static.
 */
function TabIndicator({ reduced }: { reduced: boolean }) {
  const classes = 'absolute inset-0 -z-10 rounded-md border-t-2 border-[var(--accent-brand)] bg-[var(--selected-bg)]'
  if (reduced) return <span aria-hidden="true" className={classes} />
  return (
    <motion.span layoutId="bottomnav-active" aria-hidden="true"
      transition={{ duration: 0.3, ease: EASE_OUT }} className={classes} />
  )
}

/** A modal sheet above the bar holding the secondary destinations. */
function MoreMenu({ pathname, reduced, onDismiss, onNavigate }: {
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
    const overflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'

    // `aria-modal` tells assistive tech the rest of the page is inert; Tab has
    // to agree with it, or focus walks into the page behind the overlay.
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        event.preventDefault()
        onDismiss()
        return
      }
      const panel = panelRef.current
      if (event.key !== 'Tab' || !panel) return
      const items = Array.from(panel.querySelectorAll<HTMLElement>('a[href], button:not([disabled])'))
      if (items.length === 0) {
        event.preventDefault()
        panel.focus({ preventScroll: true })
        return
      }
      const first = items[0]
      const last = items[items.length - 1]
      const active = document.activeElement
      if (!panel.contains(active)) {
        event.preventDefault()
        ;(event.shiftKey ? last : first).focus()
      } else if (event.shiftKey && (active === first || active === panel)) {
        event.preventDefault()
        last.focus()
      } else if (!event.shiftKey && active === last) {
        event.preventDefault()
        first.focus()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
    }
  }, [isPresent, onDismiss])

  return (
    <div className="fixed inset-0 z-40 md:hidden" role="presentation"
      aria-hidden={!isPresent || undefined}
      style={!isPresent ? { pointerEvents: 'none' } : undefined}>
      <motion.button type="button" aria-label="Close menu" tabIndex={-1}
        onClick={onDismiss} disabled={!isPresent}
        className="absolute inset-0 h-full w-full cursor-default bg-[var(--overlay-bg)]"
        initial={reduced ? false : { opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={reduced ? undefined : { opacity: 0 }}
        transition={{ duration: 0.18 }} />
      <motion.div
        id={isPresent ? 'mobile-more-menu' : undefined}
        ref={panelRef}
        role="dialog" aria-modal="true" aria-label="More pages" tabIndex={-1}
        className="absolute bottom-[calc(72px+env(safe-area-inset-bottom,0px))] left-3 right-3 max-h-[70vh] overflow-y-auto rounded-[var(--radius-panel)] border border-[var(--border-color)] bg-[var(--sheet-bg)] p-2 shadow-[var(--shadow-lg)]"
        initial={reduced ? false : { y: 24, opacity: 0 }}
        animate={{ y: 0, opacity: 1 }}
        exit={reduced ? undefined : { y: 24, opacity: 0 }}
        transition={{ duration: 0.24, ease: EASE_OUT }}>
        <div className="flex items-center justify-between gap-2 pl-2.5">
          <p className="text-sm font-semibold text-[var(--text-primary)]">More pages</p>
          <button type="button" onClick={onDismiss} disabled={!isPresent}
            className="min-h-[44px] min-w-[44px] rounded-md px-3 text-xs text-[var(--accent-info)]">
            Close
          </button>
        </div>
        <nav aria-label="More pages">
          {MORE_SECTIONS.map((section, index) => (
            <div key={section.id} className={section.label || index === 0 ? undefined : 'mt-2 border-t border-[var(--border-color)] pt-2'}>
              {section.label ? <p id={`more-${section.id}`} className="eyebrow px-2.5 pb-1 pt-2">{section.label}</p> : null}
              <ul aria-labelledby={section.label ? `more-${section.id}` : undefined} className="grid gap-0.5">
                {section.items.map((item) => {
                  const active = isActive(pathname, item)
                  return (
                    <li key={item.href}>
                      <IntentLink href={item.href} onClick={onNavigate}
                        tabIndex={isPresent ? undefined : -1}
                        aria-current={active ? 'page' : undefined}
                        className={cn(
                          'flex min-h-[44px] items-center gap-3 rounded-md px-2.5 text-sm transition-colors',
                          active
                            ? 'bg-[var(--selected-bg)] font-semibold text-[var(--selected-text)]'
                            : 'text-[var(--text-secondary)] hover:bg-[var(--card-hover)]',
                        )}>
                        <NavIcon path={item.icon} />
                        {item.label}
                      </IntentLink>
                    </li>
                  )
                })}
              </ul>
            </div>
          ))}
        </nav>
      </motion.div>
    </div>
  )
}
