import { NextResponse, type NextRequest } from 'next/server'

import { LAB_PATH, PLAYER_TAB, forecastLabAccess } from '@/lib/forecastLabAccess'

/*
 * Forecast Lab access. Publication rights for these estimates are not cleared, so outside
 * development the player projections need HTTP Basic credentials matching FORECAST_LAB_PASSWORD
 * (any user name). Without that variable the feature fails closed and keeps working, privately.
 *
 * The estimates live on `/projections` now, beside the public team projections, so this cannot
 * simply refuse the path: the team view must stay open to everyone. Instead
 *
 *   * `?tab=players` is the request that asks for them, and that is what gets challenged, so the
 *     locked tab can prompt for credentials by going back through the server;
 *   * every `/projections` response is `private, no-store`, so nothing keeps a copy that could be
 *     handed to a reader who did not ask for it with the credentials that produced it;
 *   * the page itself decides again, from the same function, whether to load the artifact at all.
 *     Nothing reaches an unauthorised response for this to have to strip.
 *
 * `/beta-forecast` was where the lab used to live and now redirects; the redirect reveals nothing,
 * so it is not gated.
 */
export { forecastLabAccess } from '@/lib/forecastLabAccess'

export const config = { matcher: ['/beta-forecast', '/beta-forecast/:path*', '/projections'] }

const challenge = () =>
  new NextResponse('Authentication required', {
    status: 401,
    headers: {
      'WWW-Authenticate': 'Basic realm="Forecast Lab", charset="UTF-8"',
      'Cache-Control': 'no-store',
      Vary: 'Authorization',
    },
  })

export function middleware(req: NextRequest) {
  const { pathname, searchParams } = req.nextUrl
  if (pathname.startsWith('/beta-forecast')) {
    const to = req.nextUrl.clone()
    to.pathname = LAB_PATH
    to.search = `?tab=${PLAYER_TAB}`
    return NextResponse.redirect(to, 308)
  }

  const verdict = forecastLabAccess(req.headers.get('authorization'), process.env.FORECAST_LAB_PASSWORD, process.env.NODE_ENV)
  // Only the request that asks for the player tab is challenged. Everything else on this path is
  // the public team view and is served as it always was.
  if (searchParams.get('tab') === PLAYER_TAB && verdict === 'challenge') return challenge()

  const res = NextResponse.next()
  // What this page returns depends on the request's own credentials, so no response from it may
  // ever be stored anywhere that could hand it to someone else. `no-store` is what guarantees
  // that, and it is set unconditionally rather than only for an authorised reader: a rule that
  // has to be right on the authorised branch is a rule that can be wrong. `force-dynamic` already
  // means Next marks these responses private, and this makes the same thing ours and testable.
  //
  // `Vary` is appended for the same reason, as a second line: Next rewrites it with its own
  // router fields on a rendered response, so it survives only on the challenge that is built
  // here. That is why the guarantee rests on `no-store` and not on `Vary`.
  res.headers.set('Cache-Control', 'private, no-store')
  res.headers.append('Vary', 'Authorization')
  if (verdict === 'allow') res.headers.set('X-Robots-Tag', 'noindex, nofollow')
  return res
}
