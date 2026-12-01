/**
 * @jest-environment node
 */
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { NextRequest } from 'next/server'

import { config, DEFERRED_REDIRECTS, middleware } from '@/middleware'

const visit = (path: string) => middleware(new NextRequest(`https://court.test${path}`))

test.each([
  ['/players/compare', '/players'],
  ['/predict', '/forecast?view=games'],
])('%s redirects temporarily to %s, dropping old selections', (from, to) => {
  for (const path of [from, `${from}?a=espn:1&b=espn:2&home=BOS&away=NY`, `${from}/anything`]) {
    const response = visit(path)
    // Temporary, so a browser does not keep redirecting once the feature returns.
    expect(response.status).toBe(307)
    expect(response.headers.get('location')).toBe(`https://court.test${to}`)
  }
  expect(config.matcher).toEqual(expect.arrayContaining([from, `${from}/:path*`]))
})

test('the matcher covers only the redirected routes', () => {
  expect([...config.matcher].sort()).toEqual([
    '/beta-forecast', '/beta-forecast/:path*', '/players/compare', '/players/compare/:path*', '/predict', '/predict/:path*',
    '/projections', '/projections/:path*',
  ])
})

test('the old Season Projections URL is a permanent redirect to Teams', () => {
  const response = visit('/projections/anything')
  expect(response.status).toBe(308)
  expect(response.headers.get('location')).toBe('https://court.test/season')
})

test('the older permanent redirect is unchanged', () => {
  const response = visit('/beta-forecast?x=1')
  expect(response.status).toBe(308)
  expect(response.headers.get('location')).toBe('https://court.test/forecast')
})

test('each redirect target is a served route', () => {
  for (const { to } of DEFERRED_REDIRECTS) expect(existsSync(join(process.cwd(), 'src/app/(app)', to.slice(1), 'page.tsx'))).toBe(true)
})
