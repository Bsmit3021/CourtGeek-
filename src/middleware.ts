import { NextResponse, type NextRequest } from 'next/server'

/*
 * Forecast Lab access. Publication rights for these estimates are not cleared, so outside
 * development the page needs HTTP Basic credentials matching FORECAST_LAB_PASSWORD (any user name).
 * Without that variable it fails closed with a 404: the feature keeps working, privately.
 */
export const config = { matcher: ['/beta-forecast', '/beta-forecast/:path*'] }

function same(a: string, b: string): boolean {
  if (a.length !== b.length) return false
  let diff = 0
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i)
  return diff === 0
}

export function forecastLabAccess(header: string | null, password: string | undefined, env: string | undefined): 'allow' | 'challenge' | 'hidden' {
  if (env === 'development' || env === 'test') return 'allow'
  if (!password) return 'hidden'
  if (!header?.startsWith('Basic ')) return 'challenge'
  let decoded = ''
  try {
    decoded = atob(header.slice(6))
  } catch {
    return 'challenge'
  }
  const given = decoded.slice(decoded.indexOf(':') + 1)
  return same(given, password) ? 'allow' : 'challenge'
}

export function middleware(req: NextRequest) {
  const verdict = forecastLabAccess(req.headers.get('authorization'), process.env.FORECAST_LAB_PASSWORD, process.env.NODE_ENV)
  if (verdict === 'allow') {
    const res = NextResponse.next()
    res.headers.set('X-Robots-Tag', 'noindex, nofollow')
    res.headers.set('Cache-Control', 'private, no-store')
    return res
  }
  if (verdict === 'hidden') return new NextResponse('Not found', { status: 404 })
  return new NextResponse('Authentication required', {
    status: 401,
    headers: { 'WWW-Authenticate': 'Basic realm="Forecast Lab", charset="UTF-8"', 'Cache-Control': 'no-store' },
  })
}
