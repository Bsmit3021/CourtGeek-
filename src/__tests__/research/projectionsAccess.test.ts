/** @jest-environment node */
/**
 * Who gets the player projections on /projections, and what an unauthorised reader is sent.
 *
 * The page is public: the team projections are what it is for and everyone sees them. The player
 * panel is the Forecast Lab, whose publication rights are not cleared, so the test that matters is
 * not "is there a password" but "can the estimates reach a reader who has not given one" -- through
 * the HTML, a cached copy, or the request the locked tab makes.
 */
import { NextRequest } from 'next/server'

import { forecastLabAccess } from '@/lib/forecastLabAccess'
import { config, middleware } from '@/middleware'

const basic = (pw: string) => `Basic ${Buffer.from(`any:${pw}`).toString('base64')}`
const req = (url: string, auth?: string) =>
  new NextRequest(new Request(`https://court-geek.vercel.app${url}`, auth ? { headers: { authorization: auth } } : undefined))

const env = { ...process.env }
beforeEach(() => { process.env = { ...env } as NodeJS.ProcessEnv })
afterAll(() => { process.env = env })

const production = (password?: string) => {
  Object.defineProperty(process.env, 'NODE_ENV', { value: 'production', configurable: true })
  if (password) process.env.FORECAST_LAB_PASSWORD = password
  else delete process.env.FORECAST_LAB_PASSWORD
}

describe('the gate covers the page the estimates moved to', () => {
  it('matches /projections as well as the old route', () => {
    expect(config.matcher).toContain('/projections')
    expect(config.matcher).toContain('/beta-forecast')
  })

  it('redirects the old Forecast Lab route to the player tab', () => {
    production('secret')
    const res = middleware(req('/beta-forecast'))
    expect(res.status).toBe(308)
    expect(res.headers.get('location')).toBe('https://court-geek.vercel.app/projections?tab=players')
  })
})

describe('team projections stay public', () => {
  it('serves /projections without credentials', () => {
    production('secret')
    const res = middleware(req('/projections'))
    expect(res.status).toBe(200)
    expect(res.headers.get('www-authenticate')).toBeNull()
  })

  it('serves it with no password configured at all, rather than hiding the page', () => {
    production()
    expect(middleware(req('/projections')).status).toBe(200)
    expect(middleware(req('/projections?tab=players')).status).toBe(200)
  })
})

describe('player projections are challenged', () => {
  it('asks for credentials when the request asks for the player tab', () => {
    production('secret')
    const res = middleware(req('/projections?tab=players'))
    expect(res.status).toBe(401)
    expect(res.headers.get('www-authenticate')).toMatch(/^Basic realm="Forecast Lab"/)
    expect(res.headers.get('cache-control')).toBe('no-store')
  })

  it('lets the right credentials through, unindexed and uncacheable', () => {
    production('secret')
    const res = middleware(req('/projections?tab=players', basic('secret')))
    expect(res.status).toBe(200)
    expect(res.headers.get('cache-control')).toBe('private, no-store')
    expect(res.headers.get('x-robots-tag')).toBe('noindex, nofollow')
    // the public view is not told to hide from search; only an authorised one is
    production('secret')
    expect(middleware(req('/projections')).headers.get('x-robots-tag')).toBeNull()
  })

  it('refuses the wrong ones', () => {
    production('secret')
    expect(middleware(req('/projections?tab=players', basic('nope'))).status).toBe(401)
    expect(middleware(req('/projections?tab=players', 'Basic !!!')).status).toBe(401)
  })
})

describe('a shared cache can never mix the two', () => {
  it('stores no /projections response at all, whoever asked for it', () => {
    // The guarantee rests here and not on Vary: what this page returns depends on the request's
    // credentials, so nothing may keep a copy that could be handed to someone else. Unconditional,
    // because a rule that only has to be right on the authorised branch can be wrong.
    production('secret')
    for (const url of ['/projections', '/projections?tab=players']) {
      expect(middleware(req(url, basic('secret'))).headers.get('cache-control')).toBe('private, no-store')
    }
    expect(middleware(req('/projections')).headers.get('cache-control')).toBe('private, no-store')
    expect(middleware(req('/projections?tab=players')).headers.get('cache-control')).toBe('no-store')
  })

  it('varies on the credentials as well, where the header survives', () => {
    production('secret')
    expect(middleware(req('/projections?tab=players')).headers.get('vary')).toBe('Authorization')
    expect(middleware(req('/projections')).headers.get('vary')).toBe('Authorization')
  })
})

describe('the verdict the page reads is the same one the middleware reads', () => {
  it('comes from one function', () => {
    expect(forecastLabAccess(null, 'secret', 'production')).toBe('challenge')
    expect(forecastLabAccess(basic('secret'), 'secret', 'production')).toBe('allow')
    expect(forecastLabAccess(basic('secret'), undefined, 'production')).toBe('hidden')
    expect(forecastLabAccess(null, undefined, 'development')).toBe('allow')
  })
})

describe('no other surface serves the artifact', () => {
  const read = (p: string) => require('fs').readFileSync(require('path').join(process.cwd(), p), 'utf8')
  const walk = (dir: string): string[] => require('fs').readdirSync(dir, { withFileTypes: true })
    .flatMap((e: { name: string; isDirectory(): boolean }) => {
      const full = require('path').join(dir, e.name)
      if (e.isDirectory()) return e.name === '__tests__' ? [] : walk(full)
      return /\.tsx?$/.test(e.name) ? [full] : []
    })

  it('is read in exactly one place, the projections page, behind the verdict', () => {
    const readers = walk(require('path').join(process.cwd(), 'src'))
      .filter((f: string) => /loadBetaForecast\(/.test(read(require('path').relative(process.cwd(), f))))
      .map((f: string) => require('path').relative(process.cwd(), f))
    expect(readers.sort()).toEqual(['src/app/(app)/projections/page.tsx', 'src/lib/betaForecast.ts'])
  })

  it('is served by no API route', () => {
    const api = walk(require('path').join(process.cwd(), 'src/app/api'))
      .map((f: string) => read(require('path').relative(process.cwd(), f)))
    for (const source of api) {
      expect(source).not.toMatch(/betaForecast|forecast_lab|BetaForecastSection/)
    }
  })
})
