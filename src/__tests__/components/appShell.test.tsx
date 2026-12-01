import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { AppShell } from '@/components/shell/AppShell'
import { SIDEBAR_STORAGE_KEY } from '@/components/shell/Sidebar'

let mockPathname = '/'
let mockReducedMotion = false
jest.mock('next/navigation', () => ({ usePathname: () => mockPathname }))
jest.mock('framer-motion', () => ({ ...jest.requireActual('framer-motion'),
  useReducedMotion: () => mockReducedMotion }))
jest.mock('next/link', () => ({ __esModule: true,
  default: function TestLink({ onClick, ...props }: React.ComponentProps<'a'>) {
    return <a {...props} onClick={event => { event.preventDefault(); onClick?.(event) }} />
  },
}))

/** A viewport of the given width, which can change while a shell is mounted. */
const listeners = new Set<() => void>()
let width = 1440
function setWidth(next: number) {
  width = next
  act(() => listeners.forEach(listener => listener()))
}
beforeAll(() => {
  window.matchMedia = ((query: string) => ({
    get matches() {
      const min = /min-width: ([\d.]+)px/.exec(query)
      const max = /max-width: ([\d.]+)px/.exec(query)
      return (!min || width >= Number(min[1])) && (!max || width <= Number(max[1]))
    },
    addEventListener: (_: string, listener: () => void) => listeners.add(listener),
    removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
    // framer-motion still reads the legacy pair.
    addListener: () => {},
    removeListener: () => {},
  })) as unknown as typeof window.matchMedia
})

beforeEach(() => {
  mockPathname = '/'; mockReducedMotion = false; width = 1440; listeners.clear()
  window.sessionStorage.clear(); window.localStorage.clear()
})

const chrome = (title = 'Today') =>
  <AppShell><h1 tabIndex={-1}>{title}</h1><button>Page action</button></AppShell>

const sidebarNav = () => screen.getAllByRole('navigation', { name: 'Primary' })[0]
const tabBar = () => screen.getAllByRole('navigation', { name: 'Primary' }).at(-1)!
const hrefs = (root: HTMLElement) => within(root).getAllByRole('link').map(a => a.getAttribute('href'))
const current = () => screen.getAllByRole('link').filter(a => a.getAttribute('aria-current') === 'page')
  .map(a => a.getAttribute('href'))
const moreButton = () => screen.getByRole('button', { name: 'More' })
const menu = () => screen.getByRole('dialog', { name: 'More pages' })
const noMenu = () => waitFor(() => expect(screen.queryByRole('dialog', { name: 'More pages' })).toBeNull())

describe('destinations', () => {
  test('the sidebar lists the primary destinations, League, then How It Works', () => {
    render(chrome())
    const nav = sidebarNav()
    const links = (list: HTMLElement) => within(list).getAllByRole('link')
      .map(a => [a.textContent, a.getAttribute('href')])
    const [primary, league, last, ...rest] = within(nav).getAllByRole('list')
    expect(rest).toEqual([])
    expect(links(primary)).toEqual([
      ['Today', '/'], ['Games', '/games'], ['Players', '/players'],
      ['Predictions', '/forecast'],
    ])
    expect(league).toHaveAccessibleName('League')
    expect(links(league)).toEqual([
      ['Teams', '/season'], ['Season Projections', '/projections'],
    ])
    expect(links(last)).toEqual([['How It Works', '/how-it-works']])
    expect(last.parentElement).toHaveClass('shell-section-end')
    // Neither the primary group nor How It Works carries a heading.
    expect(primary).not.toHaveAttribute('aria-labelledby')
    expect(last).not.toHaveAttribute('aria-labelledby')
    expect(nav.textContent).not.toMatch(/discover|league analytics|information/i)
  })

  test('the phone bar is four tabs and More', () => {
    render(chrome())
    expect(Array.from(tabBar().children).map(child => child.textContent))
      .toEqual(['Today', 'Games', 'Players', 'Predictions', 'More'])
    expect(hrefs(tabBar())).toEqual(['/', '/games', '/players', '/forecast'])
  })

  test('More holds exactly the destinations the bar does not', () => {
    render(chrome())
    fireEvent.click(moreButton())
    expect(hrefs(menu())).toEqual(['/season', '/projections', '/how-it-works'])
    expect(within(menu()).getAllByRole('list').map(list => list.getAttribute('aria-labelledby')))
      .toEqual(['more-league', null])
    expect(within(menu()).getByRole('list', { name: 'League' })).toBeInTheDocument()
    // How It Works sits under a divider, with no heading of its own.
    expect(menu().textContent).not.toMatch(/information/i)
    const last = within(menu()).getByRole('link', { name: 'How It Works' }).closest('ul')!
    expect(last.parentElement).toHaveClass('border-t')
  })

  test('no retired or unbuilt label appears anywhere in the chrome', () => {
    render(chrome())
    fireEvent.click(moreButton())
    // Menus only: the footer disclaimer is prose and is not navigation.
    for (const root of [sidebarNav(), tabBar(), menu()]) {
      expect(root.textContent).not.toMatch(
        /beta|forecast|\bcast\b|trending|playoffs|archive|model performance/i)
    }
  })
})

describe.each([false, true])('active route with reduced motion %s', reduced => {
  beforeEach(() => { mockReducedMotion = reduced })

  test.each([
    ['/', '/'], ['/games', '/games'], ['/games/401909326', '/games'], ['/players', '/players'],
    ['/players/espn/1966', '/players'], ['/forecast', '/forecast'],
  ])('%s marks %s in the sidebar and the bar', (pathname, href) => {
    mockPathname = pathname
    render(chrome())
    expect(current()).toEqual([href, href])
    expect(moreButton()).not.toHaveAttribute('aria-current')
  })

  test.each([
    ['/season', '/season'], ['/teams/NY', '/season'], ['/projections', '/projections'],
    ['/how-it-works', '/how-it-works'],
  ])('%s marks %s, and More on the bar', (pathname, href) => {
    mockPathname = pathname
    render(chrome())
    expect(current()).toEqual([href])
    expect(moreButton()).toHaveAttribute('aria-current', 'true')
    fireEvent.click(moreButton())
    expect(current()).toEqual([href, href])
  })

  test('a route outside the menus marks nothing', () => {
    mockPathname = '/predict'
    render(chrome())
    expect(current()).toEqual([])
    expect(moreButton()).not.toHaveAttribute('aria-current')
  })
})

describe('sidebar', () => {
  const toggle = () => screen.getByRole('button', { name: /(Collapse|Expand) sidebar/ })
  const shell = () => document.querySelector('.app-shell')!

  test('starts expanded when wide, collapses, and remembers the choice', () => {
    const view = render(chrome())
    expect(toggle()).toHaveAccessibleName('Collapse sidebar')
    expect(toggle()).toHaveAttribute('aria-expanded', 'true')
    expect(toggle()).toHaveAttribute('aria-controls', 'primary-sidebar')
    expect(document.getElementById('primary-sidebar')).toBe(sidebarNav())

    fireEvent.click(toggle())
    expect(shell()).toHaveAttribute('data-sidebar', 'collapsed')
    expect(toggle()).toHaveAccessibleName('Expand sidebar')
    expect(toggle()).toHaveAttribute('aria-expanded', 'false')
    expect(window.localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBe('collapsed')
    // A rail still names every destination.
    expect(within(sidebarNav()).getByRole('link', { name: 'Season Projections' })).toBeInTheDocument()

    view.unmount()
    render(chrome())
    expect(shell()).toHaveAttribute('data-sidebar', 'collapsed')
    fireEvent.click(toggle())
    expect(window.localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBe('expanded')
  })

  test('still works when storage throws', () => {
    const read = jest.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new Error('blocked') })
    const write = jest.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('blocked') })
    render(chrome())
    fireEvent.click(toggle())
    expect(shell()).toHaveAttribute('data-sidebar', 'collapsed')
    read.mockRestore(); write.mockRestore()
  })

  test.each(['Escape', 'outside click', 'a link', 'focus leaving'])(
    'on a tablet it opens over the page and %s closes it', how => {
      width = 900
      render(chrome())
      expect(toggle()).toHaveAttribute('aria-expanded', 'false')
      fireEvent.click(toggle())
      expect(shell()).toHaveAttribute('data-overlay', 'open')
      expect(toggle()).toHaveAttribute('aria-expanded', 'true')
      const link = within(sidebarNav()).getByRole('link', { name: 'Games' })
      if (how === 'Escape') {
        link.focus(); fireEvent.keyDown(document, { key: 'Escape' })
        expect(toggle()).toHaveFocus()
      } else if (how === 'outside click') fireEvent.click(screen.getByTestId('sidebar-backdrop'))
      else if (how === 'a link') fireEvent.click(link)
      else fireEvent.blur(link, { relatedTarget: screen.getByRole('button', { name: 'Page action' }) })
      expect(shell()).not.toHaveAttribute('data-overlay')
      expect(screen.queryByTestId('sidebar-backdrop')).toBeNull()
      // The wide-screen preference is a separate thing and was not written.
      expect(window.localStorage.getItem(SIDEBAR_STORAGE_KEY)).toBeNull()
    })

  test('focus moving within the overlay keeps it open, and widening drops it', () => {
    width = 900
    render(chrome())
    fireEvent.click(toggle())
    const nav = sidebarNav()
    fireEvent.blur(toggle(), { relatedTarget: within(nav).getByRole('link', { name: 'Games' }) })
    expect(shell()).toHaveAttribute('data-overlay', 'open')
    setWidth(1280)
    expect(shell()).not.toHaveAttribute('data-overlay')
    setWidth(900)
    expect(shell()).not.toHaveAttribute('data-overlay')
  })
})

describe.each([false, true])('More menu with reduced motion %s', reduced => {
  beforeEach(() => { mockReducedMotion = reduced; width = 375 })
  const menuLink = () => within(menu()).getByRole('link', { name: 'Season Projections' })

  test.each(['Escape', 'backdrop', 'Close', 'More'])('%s dismisses it, restores focus and allows reopening', async how => {
    render(chrome())
    const more = moreButton()
    expect(more).toHaveAttribute('aria-haspopup', 'dialog')
    more.focus(); fireEvent.click(more)
    expect(menu()).toHaveFocus()
    expect(more).toHaveAttribute('aria-expanded', 'true')
    expect(more).toHaveAttribute('aria-controls', menu().id)
    expect(document.body.style.overflow).toBe('hidden')
    menuLink().focus()
    if (how === 'Escape') fireEvent.keyDown(document, { key: 'Escape' })
    else if (how === 'backdrop') fireEvent.click(screen.getByRole('button', { name: 'Close menu' }))
    else if (how === 'Close') fireEvent.click(within(menu()).getByRole('button', { name: 'Close' }))
    else fireEvent.click(more)
    expect(more).toHaveFocus()
    expect(more).toHaveAttribute('aria-expanded', 'false')
    await noMenu()
    expect(document.body.style.overflow).toBe('')
    fireEvent.click(more)
    await waitFor(() => expect(menu()).toHaveFocus())
  })

  test('a shell rerender preserves the focused menu link', () => {
    const view = render(chrome())
    fireEvent.click(moreButton())
    const link = menuLink()
    link.focus()
    view.rerender(chrome('Updated page'))
    expect(link).toHaveFocus()
  })

  test.each(['choosing a link', 'a route change'])('%s closes it without reclaiming focus', async how => {
    const view = render(chrome())
    const more = moreButton()
    fireEvent.click(more)
    if (how === 'choosing a link') fireEvent.click(menuLink())
    mockPathname = '/projections'
    view.rerender(chrome('Projections destination'))
    const destination = screen.getByRole('heading', { name: 'Projections destination' })
    destination.focus()
    await noMenu()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(destination).toHaveFocus()
    expect(more).not.toHaveFocus()
  })

  test('growing past the phone layout closes it and releases the page', async () => {
    render(chrome())
    fireEvent.click(moreButton())
    setWidth(1024)
    await noMenu()
    expect(document.body.style.overflow).toBe('')
  })

  test('unmounting an open menu removes its Escape listener and scroll lock', () => {
    const view = render(chrome())
    const more = moreButton()
    fireEvent.click(more)
    const focus = jest.spyOn(more, 'focus')
    view.unmount()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(focus).not.toHaveBeenCalled()
    expect(document.body.style.overflow).toBe('')
  })

  // `aria-modal="true"` promises the rest of the page is inert.
  test('Tab and Shift+Tab cycle within the open menu', () => {
    render(chrome())
    fireEvent.click(moreButton())
    const dialog = menu()
    const first = within(dialog).getByRole('button', { name: 'Close' })
    const last = within(dialog).getAllByRole('link').at(-1)!
    last.focus(); fireEvent.keyDown(document, { key: 'Tab' })
    expect(first).toHaveFocus()
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true })
    expect(last).toHaveFocus()
    dialog.focus(); fireEvent.keyDown(document, { key: 'Tab', shiftKey: true })
    expect(last).toHaveFocus()
    screen.getByRole('button', { name: 'Page action' }).focus()
    fireEvent.keyDown(document, { key: 'Tab' })
    expect(first).toHaveFocus()
  })
})

test('the betting disclaimer stands without a link to a page that does not exist', () => {
  render(chrome())
  const footer = screen.getByText(/Nothing here is\s+betting advice/)
  expect(within(footer).queryByRole('link')).toBeNull()
  expect(screen.queryByRole('link', { name: 'How it works' })).toBeNull()
})
