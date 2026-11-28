import { dropPrivateRoutes } from '@/components/analytics/WebAnalytics'

const view = (url: string) => ({ type: 'pageview' as const, url })

describe('Vercel Web Analytics route filter', () => {
  test('public pages are sent unchanged', () => {
    for (const path of ['/', '/games', '/players', '/forecast', '/standings', '/projections']) {
      const event = view(`https://court-geek.vercel.app${path}`)
      expect(dropPrivateRoutes(event)).toBe(event)
    }
  })

  test('view-state query parameters survive', () => {
    const event = view('https://court-geek.vercel.app/games?date=2026-11-27&team=BOS')
    expect(dropPrivateRoutes(event)).toBe(event)
  })

  test('the gated Forecast Lab is never recorded', () => {
    expect(dropPrivateRoutes(view('https://court-geek.vercel.app/beta-forecast'))).toBeNull()
    expect(dropPrivateRoutes(view('https://court-geek.vercel.app/beta-forecast/anything'))).toBeNull()
    expect(dropPrivateRoutes(view('https://court-geek.vercel.app/beta-forecast?x=1'))).toBeNull()
  })

  test('a path that merely starts with the same letters is public', () => {
    const event = view('https://court-geek.vercel.app/beta-forecasting')
    expect(dropPrivateRoutes(event)).toBe(event)
  })
})
