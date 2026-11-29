/*
 * Who may see the player projections.
 *
 * Publication rights for these estimates are not cleared, so outside development they need HTTP
 * Basic credentials matching FORECAST_LAB_PASSWORD (any user name). Without that variable the
 * feature fails closed: `hidden`, and nothing is published.
 *
 * It lives here, apart from `src/middleware.ts`, because both the middleware and the page itself
 * have to reach the same verdict and a page may not import `next/server`. One function, two
 * callers, no second rule to drift.
 */
export const LAB_PATH = '/projections'
export const PLAYER_TAB = 'players'

export type Access = 'allow' | 'challenge' | 'hidden'

function same(a: string, b: string): boolean {
  if (a.length !== b.length) return false
  let diff = 0
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i)
  return diff === 0
}

export function forecastLabAccess(header: string | null, password: string | undefined, env: string | undefined): Access {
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
