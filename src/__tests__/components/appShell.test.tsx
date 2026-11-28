import { render, screen, within } from '@testing-library/react'
import { AppShell } from '@/components/shell/AppShell'

let mockPathname = '/'
let mockReducedMotion = false
jest.mock('next/navigation', () => ({ usePathname: () => mockPathname }))
jest.mock('framer-motion', () => ({ ...jest.requireActual('framer-motion'),
  useReducedMotion: () => mockReducedMotion }))

beforeEach(() => { mockPathname = '/'; mockReducedMotion = false; window.sessionStorage.clear() })

const chrome = (title = 'Today') =>
  <AppShell><h1 tabIndex={-1}>{title}</h1><button>Page action</button></AppShell>

/**
 * The bar used to carry four destinations and hide the rest behind a More
 * sheet. Saved and How it works are gone, so five destinations remain, the bar
 * holds all five, and the sheet was removed with them rather than shipping
 * unreachable. These tests hold that shape: every destination a tap away, and
 * no More button standing in front of nothing.
 */
const DESTINATIONS = ['/', '/games', '/players', '/forecast', '/standings']

describe.each([false, true])('app chrome with reduced motion %s', reduced => {
  beforeEach(() => { mockReducedMotion = reduced })

  test('the mobile bar carries every destination and nothing else', () => {
    render(chrome())
    const bar = screen.getAllByRole('navigation', { name: 'Primary' }).at(-1)!
    expect(within(bar).getAllByRole('link').map(a => a.getAttribute('href'))).toEqual(DESTINATIONS)
  })

  test('there is no More button, and no sheet behind it', () => {
    render(chrome())
    expect(screen.queryByRole('button', { name: 'More' })).toBeNull()
    expect(screen.queryByRole('dialog', { name: 'More pages' })).toBeNull()
  })

  test('the desktop rail offers the same destinations, each named in words', () => {
    render(chrome())
    const rail = screen.getAllByRole('navigation', { name: 'Primary' })[0]
    const links = within(rail).getAllByRole('link')
    expect(links.map(a => a.getAttribute('href'))).toEqual(DESTINATIONS)
    // An icon is not a label: every rail link carries its own text.
    for (const link of links) expect(link.textContent?.trim()).toBeTruthy()
  })

  test('the current page is the only one marked current, on both navs', () => {
    mockPathname = '/standings'
    render(chrome('Standings'))
    const current = screen.getAllByRole('link').filter(a => a.getAttribute('aria-current') === 'page')
    expect(current).toHaveLength(2) // the rail and the bar
    for (const link of current) expect(link).toHaveAttribute('href', '/standings')
  })

  test('a nested route keeps its parent destination marked current', () => {
    mockPathname = '/games/401909326'
    render(chrome('Game'))
    const current = screen.getAllByRole('link').filter(a => a.getAttribute('aria-current') === 'page')
    expect(current.map(a => a.getAttribute('href'))).toEqual(['/games', '/games'])
  })

  test('Today is current only at the root, never on every page', () => {
    mockPathname = '/players'
    render(chrome('Players'))
    const current = screen.getAllByRole('link').filter(a => a.getAttribute('aria-current') === 'page')
    expect(current.map(a => a.getAttribute('href'))).toEqual(['/players', '/players'])
  })

  test('the betting disclaimer stands without a link to a page that no longer exists', () => {
    render(chrome())
    const footer = screen.getByText(/Nothing here is\s+betting advice/)
    expect(footer).toBeInTheDocument()
    expect(within(footer).queryByRole('link')).toBeNull()
    expect(screen.queryByRole('link', { name: 'How it works' })).toBeNull()
  })
})
