import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'
import { render, screen } from '@testing-library/react'
import { AppShell } from '@/components/shell/AppShell'

jest.mock('next/navigation', () => ({ usePathname: () => '/', useRouter: () => ({ push: jest.fn() }) }))

const APP = join(process.cwd(), 'src/app/(app)')
const REMOVED = ['allstar', 'seasons', 'upsets', 'preview', 'playoffs']
const RETAINED_NAV: Array<[string, string]> = [
  ['/', ''], ['/lab', 'lab'], ['/season', 'season'], ['/games', 'games'], ['/bracket', 'bracket'],
  ['/predict', 'predict'], ['/ratings', 'ratings'], ['/accuracy', 'accuracy'], ['/about', 'about'],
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
