/**
 * The one list of destinations. The desktop sidebar, the mobile bar and the
 * More menu all read it, so they cannot disagree.
 *
 * **Only routes that exist are listed.** A destination that has no page yet
 * (playoffs, a historical archive, model performance) joins this
 * list in the change that builds its page, never before.
 */

export interface Destination {
  href: string
  label: string
  /** A 24px stroke path. Hand-written: a few glyphs do not justify a package. */
  icon: string
  /** Other route prefixes that belong to this destination. */
  owns?: string[]
  /** Routes under this one that belong to another destination. */
  excludes?: string[]
}

export interface NavSection {
  id: string
  label: string
  items: Destination[]
}

export const NAV_SECTIONS: NavSection[] = [
  {
    id: 'discover',
    label: 'Discover',
    items: [
      { href: '/', label: 'Today', icon: 'M3 10.5 12 3l9 7.5M5.5 9.5V20h13V9.5' },
      { href: '/games', label: 'Games', icon: 'M4 6.5h16v13H4zM4 10.5h16M8.5 3.5v4M15.5 3.5v4' },
      { href: '/players', label: 'Players', excludes: ['/players/compare'], icon: 'M8.5 11a3.2 3.2 0 1 0 0-6.4 3.2 3.2 0 0 0 0 6.4ZM2.8 20c0-3.2 2.6-5.3 5.7-5.3s5.7 2.1 5.7 5.3M16 11.2a2.6 2.6 0 1 0 0-5.2M17.4 14.9c2.2.4 3.8 2.2 3.8 4.6' },
      { href: '/players/compare', label: 'Compare Players', icon: 'M4 8.5h13M13.5 5 17 8.5 13.5 12M20 15.5H7M10.5 12 7 15.5l3.5 3.5' },
      { href: '/forecast', label: 'Predictions', icon: 'M3.5 16.5 9 10l4 3.5 7-8M20.5 5.5h-4.2M20.5 5.5v4.2' },
    ],
  },
  {
    id: 'league',
    label: 'League Analytics',
    items: [
      { href: '/season', label: 'Teams', icon: 'M12 3.5 19 6v5.5c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6z', owns: ['/teams'] },
      { href: '/projections', label: 'Season Projections', icon: 'M12 20.5a8.5 8.5 0 1 0 0-17 8.5 8.5 0 0 0 0 17ZM12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM12 12h.01' },
      { href: '/standings', label: 'Standings', icon: 'M4 20V10.5M10 20V4.5M16 20v-7M21 20H3' },
    ],
  },
  {
    id: 'information',
    label: 'Information',
    items: [
      { href: '/how-it-works', label: 'How It Works', icon: 'M12 20.5a8.5 8.5 0 1 0 0-17 8.5 8.5 0 0 0 0 17ZM12 11v5M12 7.8h.01' },
    ],
  },
]

const ALL = NAV_SECTIONS.flatMap((section) => section.items)

/** The four destinations that get their own tab on a phone. */
const TAB_HREFS = ['/', '/games', '/players', '/forecast']
export const MOBILE_TABS = ALL.filter((item) => TAB_HREFS.includes(item.href))

/** Everything else, still grouped, for the More menu. */
export const MORE_SECTIONS: NavSection[] = NAV_SECTIONS
  .map((section) => ({ ...section, items: section.items.filter((item) => !TAB_HREFS.includes(item.href)) }))
  .filter((section) => section.items.length > 0)

export function isActive(pathname: string, item: Destination): boolean {
  if (item.href === '/') return pathname === '/'
  const under = (prefix: string) => pathname === prefix || pathname.startsWith(`${prefix}/`)
  return !item.excludes?.some(under) && [item.href, ...(item.owns ?? [])].some(under)
}

export function NavIcon({ path }: { path: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false"
      className="h-[18px] w-[18px] shrink-0">
      <path d={path} />
    </svg>
  )
}
