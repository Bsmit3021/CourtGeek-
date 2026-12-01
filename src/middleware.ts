import { NextResponse, type NextRequest } from 'next/server'

/*
 * Redirects, and nothing else.
 *
 * `/beta-forecast` was the password-gated route the player-stat estimates used to live behind.
 * They are published now, as experimental research estimates, on `/forecast`; the old route keeps
 * resolving so a bookmark still lands somewhere useful. There is nothing left to gate here, and
 * the HTTP Basic challenge that used to live in this file is gone with the thing it protected.
 *
 * Player comparison (`/players/compare`) and hypothetical head-to-head (`/predict`) are deferred
 * until after public testing. Their pages stay in the repository and are not served; see
 * `docs/deferred-features.md`. Their redirects are TEMPORARY (307), so a browser does not
 * remember them once a feature returns. Selections in the old URL are dropped.
 */
export const config = {
  matcher: [
    '/beta-forecast', '/beta-forecast/:path*',
    '/players/compare', '/players/compare/:path*',
    '/predict', '/predict/:path*',
    '/projections', '/projections/:path*',
  ],
}

export const FORECAST_PATH = '/forecast'

/** Where each deferred route sends a visitor: the nearest feature that is available. */
export const DEFERRED_REDIRECTS: ReadonlyArray<{ from: string; to: string; search: string }> = [
  { from: '/players/compare', to: '/players', search: '' },
  { from: '/predict', to: FORECAST_PATH, search: '?view=games' },
]

/**
 * Season Projections was folded into Teams: its championship chances already
 * sit on the Teams page. Permanent, because the page is gone for good.
 */
export const PERMANENT_REDIRECTS: ReadonlyArray<{ from: string; to: string }> = [
  { from: '/projections', to: '/season' },
]

export function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl
  const moved = PERMANENT_REDIRECTS.find((r) => pathname === r.from || pathname.startsWith(`${r.from}/`))
  const deferred = DEFERRED_REDIRECTS.find((r) => pathname === r.from || pathname.startsWith(`${r.from}/`))
  const to = req.nextUrl.clone()
  to.pathname = moved?.to ?? deferred?.to ?? FORECAST_PATH
  to.search = deferred?.search ?? ''
  return NextResponse.redirect(to, moved ? 308 : deferred ? 307 : 308)
}
