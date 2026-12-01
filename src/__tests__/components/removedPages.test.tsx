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
// `standings` was removed on owner instruction (2026-11-30); the standings
// sections on Today, Games, Teams and team profiles stay.
// `projections` joined on owner instruction (2026-12): Season Projections folded
// into Teams, and its old URL redirects there.
const REMOVED = ['allstar', 'seasons', 'upsets', 'preview', 'playoffs', 'lab', 'bracket',
  'ratings', 'accuracy', 'saved', 'about', 'standings', 'projections']
// Every destination in the chrome. Each must be linked AND have a route behind
// it: a sidebar that 404s is worse than one item short.
const RETAINED_NAV: Array<[string, string]> = [
  ['/', ''], ['/games', 'games'], ['/players', 'players'], ['/forecast', 'forecast'],
  ['/season', 'season'],
]
// Deferred until after public testing: the page stays in the repository, is not
// served (the middleware redirects it) and nothing a reader can reach links to it.
const DEFERRED: Array<[string, string]> = [
  ['/players/compare', 'players/compare'],
  ['/predict', 'predict'],
]
// The preserved implementations, which may still name their own routes. None is
// imported by a served page; the test below checks that.
const PRESERVED = ['src/app/(app)/predict/', 'src/app/(app)/players/compare/', 'src/components/compare/',
  'src/components/forecast/QuickPicks.tsx', 'src/lib/compareParams.ts', 'src/middleware.ts']
const preserved = (path: string) => PRESERVED.some((prefix) => path.slice(process.cwd().length + 1).startsWith(prefix))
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
  // Preserved implementations, and the redirect itself, may name the old route.
  const offenders = sources(join(process.cwd(), 'src'))
    .filter((path) => !preserved(path) && pattern.test(readFileSync(path, 'utf8')))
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

test.each(DEFERRED)('%s keeps its implementation for later restoration', (_, directory) => {
  expect(existsSync(join(APP, directory, 'page.tsx'))).toBe(true)
})

test('no served source links to, or imports, a deferred feature', () => {
  const served = sources(join(process.cwd(), 'src')).filter((path) => !preserved(path))
  const linking = served.filter((path) => /['"`](\/predict|\/players\/compare)(?=[/'"`?#])/.test(readFileSync(path, 'utf8')))
  expect(linking).toEqual([])
  const importing = served.filter((path) => /from ['"][^'"]*(components\/compare\/|QuickPicks|compareParams|\/predict\/|MatchupPicker)/.test(readFileSync(path, 'utf8')))
  expect(importing).toEqual([])
})

test('no deferred page is offered by the shell', () => {
  render(<AppShell><h1>Today</h1></AppShell>)
  const hrefs = screen.getAllByRole('link', { hidden: true }).map((link) => link.getAttribute('href') ?? '')
  for (const [href] of DEFERRED) expect(hrefs.filter((h) => h === href || h.startsWith(`${href}?`))).toEqual([])
  expect(document.body.textContent).not.toMatch(/compare players|head.to.head/i)
})

// Game pages read the matchup artifact only to know which team codes have a team page.
// Its ratings and pairings are not rebuilt while head-to-head is deferred, so nothing served
// may show a figure from it.
test('no served page takes a statistic from the deferred matchup artifact', () => {
  const served = sources(join(process.cwd(), 'src'))
    .filter((path) => !preserved(path) && !/src\/lib\/(history|matchupFreshness)\.ts$/.test(path))
  const reading = served.filter((path) => /getMatchups\(\)[^\n]*\.(matchups|elo)\b|\bmatchups\.(matchups|elo)\b/.test(readFileSync(path, 'utf8')))
  expect(reading).toEqual([])
  const users = served.filter((path) => /getMatchups\(/.test(readFileSync(path, 'utf8')))
  expect(users.map((path) => path.slice(process.cwd().length + 1))).toEqual(['src/app/(app)/games/[id]/page.tsx'])
  expect(readFileSync(users[0], 'utf8').match(/getMatchups\(\)[^\n]*/g)).toEqual([expect.stringContaining('.teams')])
  expect(served.filter((path) => /from '@\/lib\/matchupFreshness'/.test(readFileSync(path, 'utf8')))).toEqual([])
})

test('/beta-forecast is not a page any more: the middleware redirects it to /forecast', () => {
  // The old route still resolves -- a bookmark lands on /forecast -- but it is a redirect in the
  // middleware, not a page of its own.
  expect(existsSync(join(APP, 'beta-forecast'))).toBe(false)
  const middleware = readFileSync(join(process.cwd(), 'src/middleware.ts'), 'utf8')
  expect(middleware).toMatch(/\/beta-forecast/)
  expect(middleware).toMatch(/NextResponse\.redirect/)
})
