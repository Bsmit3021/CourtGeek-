import { NextResponse, type NextRequest } from 'next/server'

/*
 * One redirect, and nothing else.
 *
 * `/beta-forecast` was the password-gated route the player-stat estimates used to live behind.
 * They are published now, as experimental research estimates, on `/forecast`; the old route keeps
 * resolving so a bookmark still lands somewhere useful. There is nothing left to gate here, and
 * the HTTP Basic challenge that used to live in this file is gone with the thing it protected.
 */
export const config = { matcher: ['/beta-forecast', '/beta-forecast/:path*'] }

export const FORECAST_PATH = '/forecast'

export function middleware(req: NextRequest) {
  const to = req.nextUrl.clone()
  to.pathname = FORECAST_PATH
  to.search = ''
  return NextResponse.redirect(to, 308)
}
