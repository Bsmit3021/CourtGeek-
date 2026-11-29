import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { render, screen } from '@testing-library/react'
import { AppShell } from '@/components/shell/AppShell'

jest.mock('next/navigation', () => ({ usePathname: () => '/', useRouter: () => ({ push: jest.fn() }) }))

const APP = join(process.cwd(), 'src/app/(app)')
// `saved` and `about` joined this list on owner instruction: the Saved
// placeholder and the How it works page were removed outright, routes and all,
// unlike the delinked pages below. Nothing in the product may link to them —
// `/about` had three deep links (#simulation, #missing, #benchmark) and those
// went with it, because a sentence a reader cannot follow up beats one that 404s.
const REMOVED = ['allstar', 'seasons', 'upsets', 'preview', 'playoffs', 'lab', 'bracket',
  'ratings', 'accuracy', 'saved', 'about']
// The five consumer destinations. Each must be in the chrome AND have a route
// behind it: a sidebar that 404s is worse than one item short.
const RETAINED_NAV: Array<[string, string]> = [
  ['/', ''], ['/games', 'games'], ['/players', 'players'], ['/forecast', 'forecast'],
  ['/standings', 'standings'],
]
// Delinked, NOT removed. These left the chrome in the same instruction and
// their routes, data and tests stay exactly as they were, so a bookmark still
// resolves. This is the half of the change that is easy to undo by accident.
const DELINKED: Array<[string, string]> = [
  ['/season', 'season'], ['/projections', 'projections'],
  ['/predict', 'predict'],
]
const sources = (dir: string): string[] => readdirSync(dir).flatMap((name) => {
  const path = join(dir, name)
  if (statSync(path).isDirectory()) return name === '__tests__' ? [] : sources(path)
  return /\.tsx?$/.test(name) ? [path] : []
})

test.each(REMOVED)('/%s has no route, so it answers with the not-found page', (route) => {
  expect(existsSync(join(APP, route))).toBe(false)
})

test('no application source still links to a removed page', () => {
  const pattern = new RegExp(`['"\`]/(${REMOVED.join('|')})(?=[/'"\`?#])`)
  const offenders = sources(join(process.cwd(), 'src')).filter((path) => pattern.test(readFileSync(path, 'utf8')))
  expect(offenders).toEqual([])
})

test('the shell offers no removed page and every retained link has a route', () => {
  render(<AppShell><h1>Today</h1></AppShell>)
  const hrefs = screen.getAllByRole('link', { hidden: true }).map((link) => link.getAttribute('href'))
  for (const route of REMOVED) expect(hrefs.some((href) => href === `/${route}` || href?.startsWith(`/${route}/`))).toBe(false)
  for (const [href, directory] of RETAINED_NAV) {
    expect(hrefs).toContain(href)
    expect(existsSync(join(APP, directory, 'page.tsx'))).toBe(true)
  }
})

test.each(['/teams/[abbr]', '/players/[provider]/[id]', '/games/[id]'])('%s, reached from Today and Games, keeps its route', (route) => {
  expect(existsSync(join(APP, route, 'page.tsx'))).toBe(true)
})

test.each(DELINKED)('%s keeps its route after leaving the chrome', (href, directory) => {
  expect(existsSync(join(APP, directory, 'page.tsx'))).toBe(true)
})

test('no delinked page is still offered by the shell', () => {
  render(<AppShell><h1>Today</h1></AppShell>)
  const hrefs = screen.getAllByRole('link', { hidden: true }).map((link) => link.getAttribute('href'))
  for (const [href] of DELINKED) expect(hrefs).not.toContain(href)
})

test('/beta-forecast is not a page any more: the middleware redirects it to the player tab', () => {
  // The Forecast Lab moved onto /projections. The old route still resolves -- a bookmark lands on
  // the player tab -- but it is a redirect in the middleware, not a page of its own.
  expect(existsSync(join(APP, 'beta-forecast'))).toBe(false)
  const middleware = readFileSync(join(process.cwd(), 'src/middleware.ts'), 'utf8')
  expect(middleware).toMatch(/\/beta-forecast/)
  expect(middleware).toMatch(/NextResponse\.redirect/)
})
